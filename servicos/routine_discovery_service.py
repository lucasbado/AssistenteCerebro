"""Descobre padrões a partir de observações datadas, sem usar scores inflados."""
from collections import Counter, defaultdict
import asyncio
from time import monotonic
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, and_, or_
from banco.database import AsyncSessionLocal
from banco.models import EventoEpisodicoDB
from servicos.catalogo_rotinas import catalogo_rotinas
from servicos.tempo import horario_local, periodo_do_dia, utc
from servicos.atividade import processo_pc


class RoutineDiscoveryService:
    MIN_SAMPLES = 5
    MIN_DAYS = 3
    CACHE_SEGUNDOS = 21600
    MAX_OBSERVACOES = 5000

    def __init__(self):
        self.catalogo = catalogo_rotinas
        self._cache = None
        self._lock = asyncio.Lock()

    async def _get_existing_routine_names(self):
        return {r["nome"].strip().casefold() for r in await self.catalogo.existentes()}

    async def discover_suggestions(self, min_confidence=0.8):
        if not 0 <= min_confidence <= 1:
            raise ValueError("A confiança deve estar entre 0 e 1.")
        chave = (AsyncSessionLocal, min_confidence)
        async with self._lock:
            if self._cache and self._cache[0] == chave and monotonic() - self._cache[1] < self.CACHE_SEGUNDOS:
                sugestoes = deepcopy(self._cache[2])
            else:
                agora = datetime.now(timezone.utc)
                async with AsyncSessionLocal() as session:
                    resultado = await session.execute(select(
                        EventoEpisodicoDB.timestamp, EventoEpisodicoDB.tipo, EventoEpisodicoDB.origem,
                        EventoEpisodicoDB.payload,
                    ).where(
                        EventoEpisodicoDB.timestamp >= agora - timedelta(days=21),
                        EventoEpisodicoDB.timestamp <= agora,
                        or_(and_(EventoEpisodicoDB.tipo.in_(["APP_FOREGROUND", "PC_ACTIVITY"]),
                                 EventoEpisodicoDB.origem.in_(["ANDROID", "PC"])),
                            and_(EventoEpisodicoDB.tipo == 'SISTEMA_COMANDO_INTERNO', EventoEpisodicoDB.origem == 'USUARIO')),
                    ).order_by(EventoEpisodicoDB.timestamp.desc()).limit(self.MAX_OBSERVACOES))
                    observacoes = resultado.all()
                sugestoes = self.analisar(observacoes, min_confidence, agora)
                self._cache = chave, monotonic(), deepcopy(sugestoes)
        existentes = await self._get_existing_routine_names()
        return [s for s in sugestoes
                if s["conteudo"]["nome"].strip().casefold() not in existentes]

    def analisar(self, observacoes, min_confidence=0.8, agora=None):
        agora = agora or datetime.now(timezone.utc)
        sessoes = {"mobile": [], "pc": []}
        for evento in sorted(observacoes, key=lambda e: utc(e.timestamp)):
            ts = utc(evento.timestamp)
            if not agora - timedelta(days=21) <= ts <= agora:
                continue
            if evento.origem not in ("ANDROID", "PC") or evento.tipo not in ("APP_FOREGROUND", "PC_ACTIVITY"):
                continue
            dados = evento.payload or {}
            if dados.get("heartbeat"):
                continue
            dispositivo = "mobile" if evento.tipo == "APP_FOREGROUND" else "pc"
            alvo = str(dados.get("pacote") or "") if dispositivo == "mobile" else processo_pc(dados)
            if not alvo or "assistentecell" in alvo.lower() or alvo.startswith("sistema."):
                continue
            if dispositivo == "pc" and alvo in {"explorer.exe", "dwm.exe", "svchost.exe"}:
                continue
            lista = sessoes[dispositivo]
            # Mudanças de título/aba e heartbeats não são novas aberturas.
            if lista and lista[-1][1] == alvo and ts - lista[-1][0] < timedelta(minutes=30):
                continue
            lista.append((ts, alvo))

        sugestoes = []

        def adicionar(nome, skill, alvo, evidencia, pacote="sistema.periodo", periodo=None):
            sucessos, total, datas, ultimo = evidencia
            confianca = sucessos / total if total else 0
            if (sucessos < self.MIN_SAMPLES or len(datas) < self.MIN_DAYS
                    or confianca < min_confidence or agora - ultimo > timedelta(days=7)):
                return
            sugestoes.append({"tipo": "sugestao_regra", "conteudo": {
                "nome": nome, "skill_id": skill, "trigger_package": pacote,
                "action_type": "PC_COMMAND" if skill in {"automacao_cross", "automacao_temporal_pc"} else "OPEN_APP",
                "action_parameter": f"abrir_app:{alvo}" if skill in {"automacao_cross", "automacao_temporal_pc"} else alvo,
                "periodo": periodo,
                "evidencia": {"amostras": sucessos, "oportunidades": total,
                              "dias_distintos": len(datas), "confianca": round(confianca, 3),
                              "ultima_observacao": ultimo.isoformat(), "janela_dias": 21},
                "justificativa": f"Padrão observado em {sucessos} de {total} oportunidades, "
                                 f"em {len(datas)} dias distintos ({confianca:.0%}).",
            }})

        mobile, pc = sessoes["mobile"], sessoes["pc"]
        for tipo, destinos, skill in (("Fluxo", mobile, "automacao_fluxo"),
                                      ("Sinergia", pc, "automacao_cross")):
            totais = Counter()
            pares = defaultdict(list)
            ultima_oportunidade = {}
            indice = 0
            for ts, pacote in mobile:
                # Inclui também oportunidades SEM uma abertura subsequente.
                if agora - ts < timedelta(seconds=60):
                    continue
                if pacote in ultima_oportunidade and ts - ultima_oportunidade[pacote] < timedelta(minutes=10):
                    continue
                ultima_oportunidade[pacote] = ts
                totais[pacote] += 1
                while indice < len(destinos) and destinos[indice][0] <= ts:
                    indice += 1
                if indice < len(destinos):
                    quando, alvo = destinos[indice]
                    if quando - ts <= timedelta(seconds=60) and alvo != pacote:
                        pares[pacote, alvo].append(quando)
            for (pacote, alvo), datas in pares.items():
                adicionar(f"{tipo}: {pacote} ➔ {alvo}", skill, alvo,
                          (len(datas), totais[pacote], {horario_local(t).date() for t in datas}, max(datas)), pacote)

        for dispositivo, lista in sessoes.items():
            dias_periodo = defaultdict(set)
            usos = defaultdict(list)
            for ts, alvo in lista:
                periodo = periodo_do_dia(ts)
                dias_periodo[periodo].add(horario_local(ts).date())
                usos[periodo, alvo].append(ts)
            for (periodo, alvo), datas in usos.items():
                dias = {horario_local(ts).date() for ts in datas}
                # Confiança temporal mede presença em dias, não volume de eventos.
                evidencia = (len(dias), len(dias_periodo[periodo]), dias, max(datas))
                adicionar(f"Rotina {periodo}: {alvo}", f"automacao_temporal_{dispositivo}",
                          alvo, evidencia, periodo=periodo)
        sugestoes.extend(self.analisar_assistencia(observacoes, sessoes, min_confidence, agora))
        return sorted(sugestoes, key=lambda s: (-s["conteudo"]["evidencia"]["confianca"], s["conteudo"]["nome"]))

    def analisar_assistencia(self, observacoes, sessoes, min_confidence, agora):
        dias_ativos, usos, ultimo = defaultdict(set), defaultdict(set), {}
        for dispositivo, lista in sessoes.items():
            for ts, _ in lista: dias_ativos[dispositivo, periodo_do_dia(ts)].add(horario_local(ts).date())
        for e in observacoes:
            p, ts = e.payload or {}, utc(e.timestamp)
            if not (agora - timedelta(days=21) <= ts <= agora): continue
            if (e.origem != 'USUARIO' or e.tipo != 'SISTEMA_COMANDO_INTERNO' or p.get('tipo') != 'ASSISTENCIA_USADA'
                or p.get('habilidade') != 'mensagens' or p.get('acao') != 'revisar' or p.get('dispositivo') not in {'PC', 'MOBILE'}): continue
            dispositivo = 'pc' if p['dispositivo'] == 'PC' else 'mobile'
            chave = dispositivo, periodo_do_dia(ts)
            usos[chave].add(horario_local(ts).date())
            dias_ativos[chave].add(horario_local(ts).date())
            ultimo[chave] = max(ultimo.get(chave, ts), ts)
        resultado = []
        for (dispositivo, periodo), dias in usos.items():
            total = len(dias_ativos[dispositivo, periodo])
            confianca = len(dias) / total
            if len(dias) < self.MIN_SAMPLES or len(dias) < self.MIN_DAYS or confianca < min_confidence or agora - ultimo[dispositivo, periodo] > timedelta(days=7): continue
            destino = 'PC' if dispositivo == 'pc' else 'MOBILE'
            resultado.append({'tipo': 'sugestao_regra', 'conteudo': {
                'nome': f'Revisar mensagens: {periodo} no ' + ('PC' if dispositivo == 'pc' else 'celular'),
                'skill_id': 'assistencia_mensagens_temporal', 'periodo': periodo, 'destino': destino,
                'evidencia': {'amostras': len(dias), 'dias_distintos': len(dias), 'oportunidades': total,
                    'confianca': round(confianca, 3), 'janela_dias': 21, 'ultima_observacao': ultimo[dispositivo, periodo].isoformat()},
                'justificativa': f'Você revisou mensagens em {len(dias)} de {total} dias ativos nesse período. Posso oferecer a revisão quando houver itens, se você aprovar.'}})
        return resultado


routine_discovery_service = RoutineDiscoveryService()
