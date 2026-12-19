from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import asyncio
import pytest
from agentes import agente_raciocinio as ar
from servicos import summary_service as summaries

def pedido(texto):
    return SimpleNamespace(categoria=ar.CategoriaEvento.SISTEMA_COMANDO_USUARIO,
        payload={"texto": texto}, metadados={}, pacote="teste", timestamp=None, id="teste")

@pytest.mark.asyncio
async def test_local_nao_consulta_memorias(monkeypatch):
    brain = object.__new__(ar.AgenteRaciocinio)
    brain._tentar_heuristica_local = lambda _: {"local": True}
    notas = Mock()
    monkeypatch.setattr(ar.obsidian_service, "listar_conhecimento_essencial", notas)
    result, _ = await brain._decidir(pedido("abrir spotify"), "abrir spotify")
    assert result == {"local": True}
    notas.assert_not_called()

@pytest.mark.asyncio
async def test_contexto_concorrente(monkeypatch):
    import threading
    evento = pedido("Qual a situação do meu PC?")
    brain = object.__new__(ar.AgenteRaciocinio)
    brain._tentar_heuristica_local = lambda _: None
    ready = threading.Event()
    def notas(_):
        assert ready.wait(2)
        return "notas"
    monkeypatch.setattr(ar.obsidian_service, "listar_conhecimento_essencial", notas)
    async def historico(_):
        ready.set()
        return ["oi"]
    brain.memoria_trabalho = SimpleNamespace(obter_contexto=historico)
    brain._harvest_current_habits = AsyncMock(return_value=["usual"])
    brain.llm = SimpleNamespace(classificar_evento=AsyncMock(return_value={}))
    await brain._decidir(evento, evento.payload["texto"].lower())
    dados = brain.llm.classificar_evento.await_args.kwargs
    assert (dados["historico"], dados["knowledge"], dados["habits"]) == (["oi"], "notas", "usual")

@pytest.mark.asyncio
async def test_resumos_uma_consulta(monkeypatch):
    from unittest.mock import MagicMock
    factory = MagicMock()
    session = factory.return_value.__aenter__.return_value
    session.execute = AsyncMock(return_value=Mock(all=lambda: [("session:x", "conversa"), ("global","g"*350)]))
    monkeypatch.setattr(summaries, "AsyncSessionLocal", factory)
    assert await summaries.SummaryService().obter_resumos_para_prompt("x") == ("g"*300, "conversa")
    session.execute.assert_awaited_once()
