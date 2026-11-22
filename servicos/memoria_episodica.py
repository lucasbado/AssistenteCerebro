from __future__ import annotations
from datetime import datetime, timedelta, timezone
from sqlalchemy.future import select
from banco.database import AsyncSessionLocal
from banco.models import EventoEpisodicoDB
from core.evento import EventoCanonico


class MemoriaEpisodica:
    """
    O Historiador do Sistema.
    Regista imutavelmente tudo o que atravessa o Kernel.
    """

    async def arquivar_evento(self, evento: EventoCanonico) -> None:
        if (evento.categoria.value == 'SISTEMA_COMANDO_INTERNO'
                and evento.payload.get('tipo') in {'TICK_AGENDA', 'TICK_TAREFAS', 'TICK_MENSAGENS', 'TICK_ROTINA'}):
            # Batidas do agendador não são acontecimentos pessoais; seus resultados continuam arquivados.
            return
        async with AsyncSessionLocal() as session:
            pai_id = getattr(evento, "evento_pai", None)

            categoria_str = "DESCONHECIDO"
            if hasattr(evento, "categoria"):
                categoria_str = str(
                    evento.categoria.value
                    if hasattr(evento.categoria, "value")
                    else evento.categoria
                )

            origem_str = "SISTEMA"
            if hasattr(evento, "origem"):
                origem_str = str(
                    evento.origem.value
                    if hasattr(evento.origem, "value")
                    else evento.origem
                )

            score = 0.0
            if hasattr(evento, "metadados") and isinstance(evento.metadados, dict):
                score = evento.metadados.get("atencao", {}).get("score", 0.0)

            # 🌟 CORREÇÃO VITAL: Clonamos o payload e injetamos o pacote para não perder o contexto
            payload_historico = dict(evento.payload) if evento.payload else {}

            pacote_app = getattr(evento, "pacote", None)
            if pacote_app:
                payload_historico["pacote"] = pacote_app

            # Mapeamento para o BD
            registro = EventoEpisodicoDB(
                id=str(evento.id),
                correlacao_id=str(getattr(evento, "correlacao_id", evento.id)),
                evento_pai_id=str(pai_id) if pai_id else None,
                timestamp=evento.timestamp,
                origem=origem_str,
                tipo=categoria_str,
                score_atencao=score,
                payload=payload_historico,  # <-- Agora salva TUDO
            )

            session.add(registro)
            await session.commit()

    async def obter_contexto_recente(self, minutos: int = 5, *, tipos=None, limite=200) -> list[dict]:
        """
        Recupera os eventos mais recentes.
        Crucial para injetar no Prompt da LLM e dar "consciência do agora" ao sistema.
        """
        # 🕒 COMPATIBILIDADE TOTAL: PostgreSQL/Neon usa DateTime(timezone=True)
        # O SQLAlchemy com asyncpg espera objetos aware se a coluna for aware.
        limite_tempo = datetime.now(timezone.utc) - timedelta(minutes=minutos)

        async with AsyncSessionLocal() as session:
            stmt = (
                select(EventoEpisodicoDB)
                .where(EventoEpisodicoDB.timestamp >= limite_tempo)
                .order_by(EventoEpisodicoDB.timestamp.desc(), EventoEpisodicoDB.id.desc())
                .limit(limite)
            )
            if tipos:
                stmt = stmt.where(EventoEpisodicoDB.tipo.in_(tipos))

            resultado = await session.execute(stmt)
            eventos_db = resultado.scalars().all()

            # Retorna uma lista limpa para ser consumida pela LLM
            return [
                {
                    "id": e.id,
                    "timestamp": e.timestamp,
                    "origem": e.origem,
                    "tipo": e.tipo,
                    "dados": e.payload,
                }
                for e in reversed(eventos_db)
            ]

    async def obter_evento_original_por_correlacao(self, correlacao_id: str) -> dict | None:
        """
        Recupera o primeiro evento (o original) de uma cadeia de correlação.
        Essencial para que agentes de síntese possam re-analisar o contexto inicial
        após receberem informações adicionais (ex: de uma pesquisa na web).
        """
        async with AsyncSessionLocal() as session:
            stmt = (
                select(EventoEpisodicoDB)
                .where(EventoEpisodicoDB.correlacao_id == correlacao_id)
                .order_by(EventoEpisodicoDB.timestamp.asc())
                .limit(1)
            )
            resultado = await session.execute(stmt)
            evento_db = resultado.scalars().first()

            if not evento_db:
                return None
            
            # Reconstroi um dicionário parecido com o EventoCanonico para o AgenteRaciocinio
            return {
                "id": evento_db.id,
                "categoria": evento_db.tipo,
                "pacote": evento_db.payload.get("pacote"),
                "payload": evento_db.payload,
            }

    async def obter_interacao_notificada(self, correlacao_id: str, notificacao_id: str | None = None) -> dict | None:
        """Feedback refere-se à sugestão mostrada, não ao primeiro sensor da conversa."""
        async with AsyncSessionLocal() as session:
            stmt = select(EventoEpisodicoDB).where(
                EventoEpisodicoDB.correlacao_id == correlacao_id,
                EventoEpisodicoDB.tipo.in_(["INTENCAO_NOTIFICACAO", "NOTIFICACAO_PRONTA_PARA_ENVIO"]),
            )
            if notificacao_id:
                stmt = stmt.where(EventoEpisodicoDB.id == notificacao_id)
            resultado = await session.execute(stmt.order_by(EventoEpisodicoDB.timestamp.desc()).limit(1))
            registro = resultado.scalars().first()
            if registro is None:
                return None
            return {"id": registro.id, "categoria": registro.tipo,
                    "pacote": registro.payload.get("pacote"), "payload": registro.payload}
