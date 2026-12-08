from fastapi import APIRouter, HTTPException, Response, Query
import logging
import os
import asyncio
import uuid
from servicos.controle_casa import controle_casa
from servicos.home_assistant_service import home_assistant_service
from core.kernel import kernel
from core.evento import EventoCanonico
from core.tipos import CategoriaEvento, OrigemEvento
from servicos.botoes import ToqueBotao, servico_botoes
from servicos.entrada_audio import EntradaAudio, entrada_audio

router = APIRouter(tags=["Home Assistant"])
logger = logging.getLogger("HomeAssistantAPI")


async def estado_luz_ponte(luz, acao):
    from api.websocket import central_alertas
    resposta = await central_alertas.executar_casa(uuid.uuid4().hex, acao, luz["entity_id"])
    if resposta.get("status") != "concluido":
        codigo = 503 if resposta.get("status") in {"sem_ponte", "ocupado"} else 502
        raise HTTPException(codigo, "A ponte da Ollie não confirmou o estado da luz")
    return {**resposta["resultado"], "attributes": {"friendly_name": luz["nome"]}}


@router.get("/ponte/luzes")
async def listar_luzes_ponte():
    luzes = controle_casa.catalogo().values()
    resultados = await asyncio.gather(*(estado_luz_ponte(luz, "consultar") for luz in luzes))
    return resultados


@router.post("/ponte/luzes/{entity_id}/alternar")
async def alternar_luz_ponte(entity_id: str):
    luz = next((item for item in controle_casa.catalogo().values() if item["entity_id"] == entity_id), None)
    if luz is None:
        raise HTTPException(404, "Luz não cadastrada na Ollie")
    return await estado_luz_ponte(luz, "alternar")

@router.post('/audio')
async def controlar_audio(pedido: EntradaAudio, response: Response):
    from api.websocket import central_alertas
    try:
        resultado = await entrada_audio.enviar(pedido, central_alertas)
    except ValueError as erro:
        raise HTTPException(409, detail=str(erro)) from erro
    if not resultado or resultado.get('status') == 'pc_offline':
        raise HTTPException(503, detail='Desktop desconectado; nenhum ajuste de áudio confirmado')
    response.status_code = 202 if resultado['status'] == 'enviado' else 200
    return {'status': 'enfileirado' if response.status_code == 202 else resultado['status'],
            'id': resultado['id'], 'consulta': '/api/v1/pc/comando/' + resultado['id']}


@router.post("/webhook")
async def ha_webhook(toque: ToqueBotao, response: Response):
    """202 confirma enfileiramento; a execução do PC possui confirmação separada."""
    try:
        resultado = await servico_botoes.receber(toque, kernel)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (ValueError, OSError) as e:
        logger.error("Configuração de botões inválida: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail="Configuração de botões indisponível") from e
    response.status_code = 202 if resultado["status"] == "aceito" else 200
    return resultado


@router.post("/buttons/preview")
async def prever_botao(toque: ToqueBotao):
    """Simula o vínculo, sem publicar eventos nem consumir cooldown."""
    try:
        return {"simulacao": True, **servico_botoes.prever(toque)}
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except (ValueError, OSError) as e:
        raise HTTPException(status_code=503, detail="Configuração de botões indisponível") from e

async def controlar_luz(comando, entity_id, response):
    # O IP privado do HA é acessível pelo desktop, não pelo Render.
    is_cloud = os.getenv("RENDER", "false").lower() in {"true", "1", "yes"} or os.name != "nt"
    if is_cloud:
        from api.websocket import central_alertas
        if not central_alertas.estado_conexoes()["pc"]["conectado"]:
            raise HTTPException(status_code=503, detail="PC desconectado: ponte local com o Home Assistant indisponível")
        evento = EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_PC,
                                origem=OrigemEvento.USUARIO, pacote="home.assistant.luz",
                                payload={"comando": comando, "parametro": entity_id})
        await kernel.publicar(evento)
        response.status_code = 202
        return {"status": "aceito", "id": evento.id, "entity_id": entity_id}
    success = await getattr(home_assistant_service, comando)(entity_id)
    if not success:
        raise HTTPException(status_code=502, detail="Home Assistant não confirmou o comando")
    return {"status": "success", "entity_id": entity_id}


ENTITY = Query(default="light.yeelink_color5_027d_light", pattern=r"^light\.[a-z0-9_]+$")


@router.post("/light/toggle")
async def api_toggle_luz(response: Response, entity_id: str = ENTITY):
    return await controlar_luz("toggle_luz", entity_id, response)

@router.post("/light/on")
async def api_ligar_luz(response: Response, entity_id: str = ENTITY):
    return await controlar_luz("ligar_luz", entity_id, response)

@router.post("/light/off")
async def api_desligar_luz(response: Response, entity_id: str = ENTITY):
    return await controlar_luz("desligar_luz", entity_id, response)
