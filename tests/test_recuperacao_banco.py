import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from sqlalchemy import event
from servicos.disponibilidade import motivo_indisponibilidade
from servicos.recuperacao_banco import espera_recuperacao, supervisionar_persistencia


async def test_recupera_automaticamente_e_volta_a_limitar_em_falha_real(banco_teste):
    async with banco_teste() as session:
        engine = session.bind
    app = FastAPI()
    app.state.modo_limitado = True
    app.state.motivo_limitado = 'quota_banco_excedida'
    etapas = []
    avancar = asyncio.Queue()
    dormindo = asyncio.Queue()
    inicializar = AsyncMock(side_effect=[RuntimeError('quota persiste'), None, None])

    async def dormir(segundos):
        await dormindo.put(segundos)
        await avancar.get()

    @asynccontextmanager
    async def limitado(app, motivo):
        app.state.modo_limitado = True
        app.state.motivo_limitado = motivo
        etapas.append('limitado')
        try:
            yield
        finally:
            etapas.append('saiu_limitado')

    @asynccontextmanager
    async def completo(app):
        etapas.append('completo')
        try:
            yield
        finally:
            etapas.append('saiu_completo')

    anterior = tuple(engine.sync_engine.dialect.dispatch.handle_error)
    async with supervisionar_persistencia(app, engine, inicializar, completo, limitado,
                                          'quota_banco_excedida', dormir=dormir):
        assert await dormindo.get() == 300
        assert inicializar.await_count == 0
        await avancar.put(True)
        assert await dormindo.get() == 600
        assert app.state.modo_limitado
        await avancar.put(True)
        async with asyncio.timeout(1):
            while app.state.modo_limitado:
                await asyncio.sleep(0)
        assert etapas[:3] == ['limitado', 'saiu_limitado', 'completo']
        assert app.state.recuperacao_banco['tentativas'] == 2
        assert app.state.recuperacao_banco['proxima_tentativa'] is None
        contexto = SimpleNamespace(original_exception=ConnectionError('conexão interrompida'))
        for callback in engine.sync_engine.dialect.dispatch.handle_error:
            if callback not in anterior:
                callback(contexto)
        assert await dormindo.get() == 15
        assert app.state.modo_limitado
        await avancar.put(True)
        async with asyncio.timeout(1):
            while app.state.modo_limitado:
                await asyncio.sleep(0)
        assert etapas.count('completo') == 2
    assert tuple(engine.sync_engine.dialect.dispatch.handle_error) == anterior
    assert etapas[-1] == 'saiu_completo'


async def test_modo_forcado_nao_tenta_retornar_sozinho(banco_teste):
    async with banco_teste() as session:
        engine = session.bind
    app = FastAPI()
    app.state.modo_limitado = True
    iniciar = AsyncMock()

    @asynccontextmanager
    async def contexto(*args):
        yield

    async with supervisionar_persistencia(app, engine, iniciar, contexto, contexto, 'configurado'):
        assert app.state.recuperacao_banco['automatica'] is False
        await asyncio.sleep(0)
    iniciar.assert_not_awaited()


def test_senha_invalida_nao_e_reclassificada_como_indisponibilidade_temporaria():
    assert motivo_indisponibilidade(RuntimeError('password authentication failed')) is None
    assert motivo_indisponibilidade(ConnectionError('sem rede')) == 'conexao_banco_indisponivel'
    assert espera_recuperacao('quota_banco_excedida', 30) == 3600
