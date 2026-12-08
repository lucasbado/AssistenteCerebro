import hashlib
import hmac
import os
import secrets
import time

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, update

from banco.database import AsyncSessionLocal
from banco.models import PareamentoOllie

router = APIRouter()
PREFIXO = "/api/v1/pareamento"
VALIDADE_CONVITE = 120


def resumo(valor: str, segredo: str) -> str:
    return hmac.new(segredo.encode(), valor.encode(), hashlib.sha256).hexdigest()


async def credencial_valida(valor: str, segredo: str) -> bool:
    async with AsyncSessionLocal() as sessao:
        registro = await sessao.get(PareamentoOllie, resumo(valor, segredo))
        return registro is not None and registro.expira_em is None


class Resgate(BaseModel):
    convite: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/convite")
async def criar_convite(response: Response):
    segredo = os.environ["OLLIE_API_TOKEN"]
    convite = secrets.token_urlsafe(32)
    agora = int(time.time())
    async with AsyncSessionLocal() as sessao:
        await sessao.execute(delete(PareamentoOllie).where(PareamentoOllie.expira_em <= agora))
        sessao.add(PareamentoOllie(resumo=resumo(convite, segredo), expira_em=agora + VALIDADE_CONVITE))
        await sessao.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"convite": convite, "validade": VALIDADE_CONVITE}


@router.post("/resgate")
async def resgatar_convite(dados: Resgate, response: Response):
    segredo = os.getenv("OLLIE_API_TOKEN")
    if not segredo:
        raise HTTPException(503, "Pareamento indisponível")
    token = "ollie_device_" + secrets.token_urlsafe(32)
    async with AsyncSessionLocal() as sessao:
        alteracao = await sessao.execute(
            update(PareamentoOllie)
            .where(PareamentoOllie.resumo == resumo(dados.convite, segredo),
                   PareamentoOllie.expira_em > int(time.time()))
            .values(resumo=resumo(token, segredo), expira_em=None)
        )
        if alteracao.rowcount != 1:
            raise HTTPException(410, "Convite expirado ou já usado")
        await sessao.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"token": token}
