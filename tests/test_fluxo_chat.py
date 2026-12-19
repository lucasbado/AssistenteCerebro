import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
import pytest
from servicos.fluxo_chat import prefixo, receber

def test_json_incompleto():
    texto = 'Olá "Lucas"\nAqui vai 🎧'
    raw = json.dumps(dict(resposta=texto, interno='oculto'))
    assert prefixo(raw) == texto
    for i in range(len(raw)):
        assert texto.startswith(prefixo(raw[:i]))
    assert not prefixo('{"comando":"apagar"}')

@pytest.mark.asyncio
async def test_parcial_sem_vazar_metadados(monkeypatch):
    from api.websocket import central_alertas
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(central_alertas,'enviar_comando_mobile',send)
    class Stream:
        close = AsyncMock()
        async def __aiter__(self):
            for value in ['{"resposta":"Primeira frase.', ' Outra.","aguarda_resposta":false}']:
                yield NS(choices=[NS(delta=NS(content=value))])
    stream = Stream()
    raw, _ = await receber(stream, 'abc')
    assert json.loads(raw)['resposta'] == 'Primeira frase. Outra.'
    assert send.await_args_list[0].args[0] == dict(tipo_ws='CHAT_PARTIAL',correlacao_id='abc',texto='Primeira frase.')
    stream.close.assert_awaited_once()
