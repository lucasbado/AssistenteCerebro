from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

from sqlalchemy import event, update
from banco.models import AgendaItemDB, EventoEpisodicoDB
from servicos.agendador_avisos import AgendadorAvisos
from servicos.agregador import AgregadorTimeline
from servicos.routine_discovery_service import RoutineDiscoveryService


async def test_timeline_filtra_no_banco_e_preserva_so_as_200_mais_recentes(banco_teste):
    agora = datetime.now(timezone.utc)
    async with banco_teste() as session, session.begin():
        for indice in range(220):
            session.add(EventoEpisodicoDB(id=f'evento-{indice}', timestamp=agora - timedelta(seconds=300 - indice),
                origem='IA', tipo='NOTIFICACAO_PRONTA_PARA_ENVIO', payload={'texto': str(indice)}))
        session.add(EventoEpisodicoDB(id='sensor-recente', timestamp=agora, origem='PC',
                                    tipo='PC_ACTIVITY', payload={'processo': 'navegador.exe'}))
    eventos = await AgregadorTimeline().obter_eventos_recentes()
    assert len(eventos) == 200
    assert eventos[0]['id'] == 'evento-20' and eventos[-1]['id'] == 'evento-219'
    assert 'sensor-recente' not in {e['id'] for e in eventos}


async def test_descoberta_nao_rebaixa_o_historico_em_cada_abertura_da_home(banco_teste):
    servico = RoutineDiscoveryService()
    servico._get_existing_routine_names = AsyncMock(return_value=set())
    async with banco_teste() as session:
        engine = session.bind
    selects = []
    def observar(conn, cursor, sql, *args):
        if 'memoria_episodica' in sql:
            selects.append(sql)
    event.listen(engine.sync_engine, 'before_cursor_execute', observar)
    try:
        assert await servico.discover_suggestions() == []
        assert await servico.discover_suggestions() == []
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', observar)
    assert len(selects) == 1 and 'LIMIT' in selects[0].upper()


async def test_agendador_espera_prazo_e_acorda_apos_commit_mas_nao_rollback(banco_teste):
    avisos = AgendadorAvisos(banco_teste)
    agora = datetime.now(timezone.utc)
    async with banco_teste() as session:
        engine = session.bind
    with avisos.observar(engine.sync_engine):
        assert await avisos.proximo_prazo(agora) is None
        async with banco_teste() as session, session.begin():
            session.add(AgendaItemDB(id='aviso', assinatura='a', tipo='lembrete', titulo='teste',
                inicio=agora + timedelta(hours=2), dia_inteiro=0, antecedencia_minutos=30,
                estado='agendado', origem='teste'))
        assert avisos.mudou.is_set()
        avisos.mudou.clear()
        assert abs(await avisos.proximo_prazo(agora) - (agora + timedelta(minutes=90)).timestamp()) < 1
        async with banco_teste() as session:
            await session.execute(update(AgendaItemDB).where(AgendaItemDB.id == 'aviso').values(estado='cancelado'))
            await session.rollback()
        assert not avisos.mudou.is_set()
        async with banco_teste() as session, session.begin():
            await session.execute(update(AgendaItemDB).where(AgendaItemDB.id == 'aviso').values(estado='cancelado'))
        assert avisos.mudou.is_set() and await avisos.proximo_prazo(agora) is None
