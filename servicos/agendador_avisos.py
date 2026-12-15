"""Acorda no próximo prazo ou após um commit, mantendo o banco ocioso entre avisos."""
import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import event, extract, func, select
from sqlalchemy.orm import Session
from banco.database import AsyncSessionLocal
from banco.models import AgendaItemDB, TarefaDB, CatalogoRotinasDB
from core.evento import EventoCanonico
from core.tipos import CategoriaEvento, OrigemEvento
from core.kernel import kernel
from servicos.catalogo_rotinas import CACHE_CATALOGO_SEGUNDOS, catalogo_rotinas
from servicos.tempo import horario_local

logger = logging.getLogger(__name__)
TABELAS_PRAZOS = frozenset((AgendaItemDB.__tablename__, TarefaDB.__tablename__))
TABELA_ROTINAS = CatalogoRotinasDB.__tablename__


class AgendadorAvisos:
    def __init__(self, factory=None):
        self.factory = factory
        self.mudou = asyncio.Event()
        self.rotinas_mudaram = asyncio.Event()
        self.ultimo_tick_rotina = 0.0

    @contextmanager
    def observar(self, engine):
        chave = ('recalcular_avisos', id(self))

        def pertence(session):
            return session.get_bind() is engine

        def flush(session, contexto):
            if pertence(session):
                tabelas = {getattr(obj, '__tablename__', '') for obj in session.new | session.dirty | session.deleted
                           if obj not in session.dirty or session.is_modified(obj, include_collections=False)}
                if tabelas:
                    session.info.setdefault(chave, set()).update(tabelas)

        def executar(contexto):
            tabela = getattr(contexto.statement, 'table', None)
            if (contexto.is_insert or contexto.is_update or contexto.is_delete) and pertence(contexto.session) and tabela is not None:
                contexto.session.info.setdefault(chave, set()).add(tabela.name)

        def commit(session):
            tabelas = session.info.pop(chave, set())
            if tabelas & TABELAS_PRAZOS:
                self.mudou.set()
            if TABELA_ROTINAS in tabelas:
                self.rotinas_mudaram.set()

        def rollback(session):
            session.info.pop(chave, None)

        listeners = [('after_flush', flush), ('do_orm_execute', executar),
                     ('after_commit', commit), ('after_rollback', rollback)]
        for nome, callback in listeners:
            event.listen(Session, nome, callback)
        try:
            yield
        finally:
            for nome, callback in listeners:
                event.remove(Session, nome, callback)

    async def proximo_prazo(self, agora=None):
        agora = agora or datetime.now(timezone.utc)
        factory = self.factory or AsyncSessionLocal
        async with factory() as session:
            proximo_agenda = await session.scalar(select(
                func.min(extract('epoch', AgendaItemDB.inicio) - AgendaItemDB.antecedencia_minutos * 60)
            ).where(AgendaItemDB.estado == 'agendado', AgendaItemDB.tipo != 'alarme',
                    AgendaItemDB.dia_inteiro == 0, AgendaItemDB.avisado_em.is_(None),
                    AgendaItemDB.inicio >= agora - timedelta(hours=1),
                    AgendaItemDB.inicio <= agora + timedelta(days=7)))
            proxima_tarefa = await session.scalar(select(func.min(extract('epoch', TarefaDB.prazo))).where(
                TarefaDB.estado == 'pendente', TarefaDB.dia_inteiro == 0,
                TarefaDB.avisado_em.is_(None), TarefaDB.prazo >= agora - timedelta(hours=1)))
        prazos = [float(valor) for valor in (proximo_agenda, proxima_tarefa) if valor is not None]
        return min(prazos) if prazos else None

    async def iniciar(self):
        async with asyncio.TaskGroup() as grupo:
            grupo.create_task(self._acompanhar(self.mudou, self._verificar_prazos))
            grupo.create_task(self._acompanhar(self.rotinas_mudaram, self._verificar_rotinas))

    async def _acompanhar(self, mudou, verificar):
        while True:
            mudou.clear()
            try:
                espera = await verificar(datetime.now(timezone.utc))
            except Exception as erro:
                logger.warning('Não foi possível conferir o próximo aviso (%s).', type(erro).__name__)
                espera = 300
            try:
                await asyncio.wait_for(mudou.wait(), timeout=espera)
            except TimeoutError:
                pass

    async def _verificar_prazos(self, agora):
        proximo = await self.proximo_prazo(agora)
        if proximo is None:
            return 3600
        espera = proximo - agora.timestamp()
        if espera > 0:
            return min(3600, espera)
        for tipo, pacote in (('TICK_AGENDA', 'sistema.agenda'), ('TICK_TAREFAS', 'sistema.tarefas')):
            await kernel.publicar(EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_INTERNO,
                origem=OrigemEvento.SISTEMA, pacote=pacote, payload={'tipo': tipo}))
        return 30

    async def _verificar_rotinas(self, agora):
        rotina = await self.proximo_tick_rotina(agora)
        if rotina is None or rotina > 0:
            return min(rotina, CACHE_CATALOGO_SEGUNDOS) if rotina is not None else CACHE_CATALOGO_SEGUNDOS
        await kernel.publicar(EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_INTERNO,
            origem=OrigemEvento.SISTEMA, pacote='sistema.relogio', payload={'tipo': 'TICK_ROTINA'}))
        self.ultimo_tick_rotina = agora.timestamp()
        return 60

    async def proximo_tick_rotina(self, agora):
        local = horario_local(agora)
        candidatos = []
        for rotina in await catalogo_rotinas.listar('ativas'):
            if not rotina.get('ativa'):
                continue
            gatilho = rotina.get('gatilho', {})
            if gatilho.get('tipo') == 'EVENTO_SISTEMA' and gatilho.get('evento') == 'TICK_ROTINA':
                candidatos.append(max(0, 60 - (agora.timestamp() - self.ultimo_tick_rotina)))
                continue
            if gatilho.get('tipo') != 'TIME_RANGE' or gatilho.get('evento', 'TICK_ROTINA') != 'TICK_ROTINA':
                continue
            try:
                inicio = datetime.strptime(gatilho['inicio'], '%H:%M').time()
                fim = datetime.strptime(gatilho['fim'], '%H:%M').time()
            except (KeyError, TypeError, ValueError):
                continue
            hora = local.time().replace(second=0, microsecond=0)
            dentro = inicio <= hora <= fim if inicio <= fim else hora >= inicio or hora <= fim
            if dentro:
                candidatos.append(max(0, 60 - (agora.timestamp() - self.ultimo_tick_rotina)))
            else:
                alvo = datetime.combine(local.date(), inicio, tzinfo=local.tzinfo)
                if alvo <= local:
                    alvo += timedelta(days=1)
                candidatos.append((alvo - local).total_seconds())
        return min(candidatos) if candidatos else None
