from datetime import datetime, timedelta, timezone
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock

from sqlalchemy import event, update
from banco import telemetria
from banco.models import AgendaItemDB, CatalogoRotinasDB, EventoEpisodicoDB
from servicos.agendador_avisos import AgendadorAvisos
from servicos.agregador import AgregadorTimeline
from servicos.routine_discovery_service import RoutineDiscoveryService
from servicos import catalogo_rotinas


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


async def test_agendador_commit_do_catalogo_acorda_so_rotinas(banco_teste):
    avisos = AgendadorAvisos(banco_teste)
    async with banco_teste() as session:
        engine = session.bind
    with avisos.observar(engine.sync_engine):
        async with banco_teste() as session, session.begin():
            session.add(CatalogoRotinasDB(id=1, versao=1, dados={}))
    assert avisos.rotinas_mudaram.is_set()
    assert not avisos.mudou.is_set()


async def test_catalogo_revalida_so_versao_e_nao_incrementa_em_noop(banco_teste, monkeypatch):
    agora = 1000
    monkeypatch.setattr(catalogo_rotinas, "monotonic", lambda: agora)
    catalogo = catalogo_rotinas.CatalogoRotinas({})
    assert await catalogo.listar("ativas") == []
    async with banco_teste() as session:
        engine = session.bind
    consultas = []

    def registrar(conn, cursor, sql, *args):
        consultas.append(sql)

    event.listen(engine.sync_engine, "before_cursor_execute", registrar)
    try:
        assert await catalogo.listar("rejeitadas") == []
        assert not consultas
        agora += catalogo_rotinas.CACHE_CATALOGO_SEGUNDOS + 1
        assert await catalogo.listar("ativas") == []
        assert len(consultas) == 1 and "dados" not in consultas[0]
        assert await catalogo.adicionar_sugestoes([]) == 0
        assert not any(sql.startswith("UPDATE catalogo_rotinas") for sql in consultas)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", registrar)


def test_telemetria_mede_sem_consumir_cursor_nem_expor_dados(monkeypatch, caplog):
    agora = 0
    callbacks = {}
    monkeypatch.setattr(telemetria, "monotonic", lambda: agora)
    monkeypatch.setattr(telemetria.event, "listen", lambda engine, name, fn: callbacks.update({name: fn}))
    telemetria.registrar_transferencia(object())
    medir = callbacks["after_cursor_execute"]
    cursor = SimpleNamespace(description=[("dados", 25)], _rows=deque([("conteúdo privado",)]))
    sql = "SELECT dados FROM catalogo_rotinas WHERE id = 1"
    contexto = SimpleNamespace(compiled=None)
    medir(None, cursor, sql, (), contexto, False)
    assert list(cursor._rows) == [("conteúdo privado",)]
    agora = telemetria.INTERVALO
    with caplog.at_level("INFO", logger=telemetria.logger.name):
        medir(None, SimpleNamespace(description=None), "COMMIT", (), contexto, False)
    assert "tabela=catalogo_rotinas chamadas=1 linhas=1 bytes_estimados=28" in caplog.text
    assert "conteúdo privado" not in caplog.text and sql not in caplog.text
