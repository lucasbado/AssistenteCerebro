import asyncio

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from api import pareamento
from api.auth import AuthMiddleware
from banco.models import PareamentoOllie


@pytest.mark.asyncio
async def test_convite_expira_e_so_conecta_um_dispositivo(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'pairing.db'}")
    monkeypatch.setattr(pareamento, "AsyncSessionLocal", async_sessionmaker(engine))
    monkeypatch.setenv("OLLIE_API_TOKEN", "token-mestre")
    agora = 1000
    monkeypatch.setattr(pareamento, "time", type("Relogio", (), {"time": staticmethod(lambda: agora)}))
    app = FastAPI()
    app.add_middleware(AuthMiddleware)
    app.include_router(pareamento.router, prefix=pareamento.PREFIXO)
    app.get("/protegido")(lambda: {"ok": True})
    convite = pareamento.PREFIXO + "/convite"
    resgate = pareamento.PREFIXO + "/resgate"
    mestre = {"Authorization": "Bearer token-mestre"}

    try:
        async with engine.begin() as conn:
            await conn.run_sync(PareamentoOllie.__table__.create)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://ollie.test") as client:
            assert (await client.post(convite)).status_code == 401
            resposta = await client.post(convite, headers=mestre)
            codigo = resposta.json()["convite"]
            assert resposta.headers["Cache-Control"] == "no-store"
            assert (await client.get("/protegido", headers={"Authorization": f"Bearer {codigo}"})).status_code == 401
            a, b = await asyncio.gather(*(client.post(resgate, json={"convite": codigo}) for _ in range(2)))
            assert sorted([a.status_code, b.status_code]) == [200, 410]
            token = (a if a.status_code == 200 else b).json()["token"]
            dispositivo = {"Authorization": f"Bearer {token}"}
            assert (await client.get("/protegido", headers=dispositivo)).status_code == 200
            assert (await client.post(convite, headers=dispositivo)).status_code == 401
            outro = (await client.post(convite, headers=mestre)).json()["convite"]
            agora += pareamento.VALIDADE_CONVITE
            assert (await client.post(resgate, json={"convite": outro})).status_code == 410
            monkeypatch.setenv("OLLIE_API_TOKEN", "outro-token-mestre")
            assert (await client.get("/protegido", headers=dispositivo)).status_code == 401
    finally:
        await engine.dispose()
