"""Troca os agentes de forma supervisionada sem derrubar os sockets dos dispositivos."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy import event
from servicos.disponibilidade import motivo_indisponibilidade

logger = logging.getLogger(__name__)


def espera_recuperacao(motivo, falhas):
    base, teto = (300, 3600) if motivo == 'quota_banco_excedida' else (15, 300)
    return min(teto, base * 2 ** min(falhas, 8))


@asynccontextmanager
async def supervisionar_persistencia(app, engine, inicializar, completo, limitado, motivo=None,
                                    dormir=asyncio.sleep):
    indisponivel = asyncio.Event()
    app.state.recuperacao_banco = {'automatica': motivo != 'configurado', 'tentativas': 0,
                                  'proxima_tentativa': None}

    def falha_conexao(contexto):
        causa = contexto.original_exception
        novo_motivo = motivo_indisponibilidade(causa)
        if novo_motivo and not app.state.modo_limitado:
            app.state.modo_limitado = True
            app.state.motivo_limitado = novo_motivo
            indisponivel.set()

    async with AsyncExitStack() as modos:
        await modos.enter_async_context(limitado(app, motivo) if motivo else completo(app))
        if motivo == 'configurado':
            yield
            return
        event.listen(engine.sync_engine, 'handle_error', falha_conexao)

        async def monitorar():
            falhas = 0
            completo_ativo = motivo is None
            while True:
                if completo_ativo:
                    await indisponivel.wait()
                    indisponivel.clear()
                    await modos.aclose()
                    await modos.enter_async_context(limitado(app, app.state.motivo_limitado))
                    completo_ativo = False
                    falhas = 0

                estado = app.state.recuperacao_banco
                espera = espera_recuperacao(app.state.motivo_limitado, falhas)
                estado['proxima_tentativa'] = (datetime.now(timezone.utc) + timedelta(seconds=espera)).isoformat()
                await dormir(espera)
                estado['tentativas'] += 1
                try:
                    await engine.dispose()
                    async with asyncio.timeout(30):
                        await inicializar()
                except Exception as erro:
                    # Detalhes de conexão podem conter credenciais. O estado público só usa códigos.
                    falhas += 1
                    logger.warning('Banco ainda indisponível na tentativa %s (%s).', estado['tentativas'],
                                   type(erro).__name__)
                    continue

                await modos.aclose()
                try:
                    await modos.enter_async_context(completo(app))
                except Exception as erro:
                    logger.error('Falha ao retomar agentes após recuperar o banco (%s).', type(erro).__name__)
                    await modos.enter_async_context(limitado(app, app.state.motivo_limitado))
                    falhas += 1
                    continue
                app.state.modo_limitado = False
                app.state.motivo_limitado = None
                completo_ativo = True
                estado['proxima_tentativa'] = None
                logger.info('Persistência recuperada. Ollie retomou o modo completo.')

        tarefa = asyncio.create_task(monitorar(), name='recuperacao-persistencia')
        try:
            yield
        finally:
            tarefa.cancel()
            await asyncio.gather(tarefa, return_exceptions=True)
            event.remove(engine.sync_engine, 'handle_error', falha_conexao)
