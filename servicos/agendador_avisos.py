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
from servicos.catalogo_rotinas import catalogo_rotinas
from servicos.tempo import horario_local

logger = logging.getLogger(__name__)
TABELAS = frozenset((AgendaItemDB.__tablename__, TarefaDB.__tablename__, CatalogoRotinasDB.__tablename__))


class AgendadorAvisos:
    def __init__(self, factory=None):
        self.factory = factory
        self.mudou = asyncio.Event()
        self.ultimo_tick_rotina = 0.0

    @contextmanager
    def observar(self, engine):
        chave = ('recalcular_avisos', id(self))

        def pertence(session):
            return session.get_bind() is engine

        def flush(session, contexto):
            if pertence(session) and any(getattr(obj, '__tablename__', '') in TABELAS
                                        for obj in session.new | session.dirty | session.deleted):
                session.info[chave] = True

        def executar(contexto):
            tabela = getattr(contexto.statement, 'table', None)
            if ((contexto.is_update or contexto.is_delete) and pertence(contexto.session)
                    and getattr(tabela, 'name', '') in TABELAS):
                contexto.session.info[chave] = True

        def commit(session):
            if session.info.pop(chave, False):
                self.mudou.set()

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
        while True:
            self.mudou.clear()
            try:
                agora = datetime.now(timezone.utc)
                proximo = await self.proximo_prazo(agora)
                espera = 3600 if proximo is None else min(3600, max(0, proximo - agora.timestamp()))
                rotina = await self.proximo_tick_rotina(agora)
                if espera <= 0:
                    for tipo, pacote in (('TICK_AGENDA', 'sistema.agenda'), ('TICK_TAREFAS', 'sistema.tarefas')):
                        await kernel.publicar(EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_INTERNO,
                            origem=OrigemEvento.SISTEMA, pacote=pacote, payload={'tipo': tipo}))
                    # Uma falha de entrega continua elegível para a próxima tentativa.
                    espera = 30
                if rotina is not None:
                    if rotina <= 0:
                        await kernel.publicar(EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_INTERNO,
                            origem=OrigemEvento.SISTEMA, pacote='sistema.relogio', payload={'tipo': 'TICK_ROTINA'}))
                        self.ultimo_tick_rotina = agora.timestamp()
                        rotina = 60
                    espera = min(espera, rotina)
            except Exception as erro:
                logger.warning('Não foi possível conferir o próximo aviso (%s).', type(erro).__name__)
                espera = 300
            try:
                await asyncio.wait_for(self.mudou.wait(), timeout=espera)
            except TimeoutError:
                pass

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
