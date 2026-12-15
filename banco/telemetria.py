"""Estimativa do volume de resultados PostgreSQL, sem registrar SQL ou valores."""
from collections import deque
from hashlib import sha256
import json
import logging
import re
from time import monotonic

from sqlalchemy import event

logger = logging.getLogger("ollie.banco.transferencia")
INTERVALO = 300
MAX_CONSULTAS = 256
TAMANHOS_FIXOS = {16: 1, 20: 8, 21: 2, 23: 4, 700: 4, 701: 8, 1082: 4,
                 1083: 8, 1114: 8, 1184: 8, 1186: 16, 2950: 16}


def _bytes_campo(valor, oid):
    if valor is None:
        return 0
    if oid in (114, 3802) or isinstance(valor, (dict, list, tuple)):
        return len(json.dumps(valor, ensure_ascii=False, default=str).encode("utf-8")) + (oid == 3802)
    if isinstance(valor, str):
        return len(valor.encode("utf-8"))
    if isinstance(valor, (bytes, bytearray, memoryview)):
        return len(valor)
    if oid in TAMANHOS_FIXOS:
        return TAMANHOS_FIXOS[oid]
    return len(str(valor).encode("utf-8"))


def registrar_transferencia(engine):
    inicio = monotonic()
    totais = {}

    def medir(conn, cursor, sql, parametros, contexto, executemany):
        nonlocal inicio
        agora = monotonic()
        if agora - inicio >= INTERVALO:
            for (consulta, tabela), (chamadas, linhas, volume, sem_medicao) in totais.items():
                logger.info("db_result consulta=%s tabela=%s chamadas=%d linhas=%d bytes_estimados=%d sem_medicao=%d",
                            consulta, tabela, chamadas, linhas, volume, sem_medicao)
            totais.clear()
            inicio = agora
        if not cursor.description:
            return
        try:
            from banco.models import Base
            # O asyncpg adaptado pelo SQLAlchemy guarda os resultados já recebidos aqui.
            # Ler o buffer sem retirar linhas preserva o cursor para a aplicação.
            registros = getattr(cursor, "_rows", None)
            medivel = isinstance(registros, deque) and not getattr(cursor, "server_side", False)
            oids = [coluna[1] for coluna in cursor.description]
            volume = sum(7 + sum(4 + _bytes_campo(valor, oid)
                                 for valor, oid in zip(linha, oids))
                         for linha in registros) if medivel else 0
            modelo = str(contexto.compiled) if contexto.compiled is not None else sql
            consulta = sha256(modelo.encode("utf-8")).hexdigest()[:16]
            nomes = re.findall(r'\b(?:FROM|JOIN|UPDATE|INTO)\s+"?([a-z_][a-z_0-9]*)', modelo, re.I)
            tabela = ",".join(dict.fromkeys(nome for nome in nomes if nome in Base.metadata.tables)) or "-"
            chave = (consulta, tabela)
            if chave not in totais and len(totais) >= MAX_CONSULTAS:
                chave = ("outras", "-")
            dados = totais.setdefault(chave, [0, 0, 0, 0])
            dados[0] += 1
            dados[1] += len(registros) if medivel else 0
            dados[2] += volume
            dados[3] += not medivel
        except Exception:
            totais.setdefault(("erro_medicao", "-"), [0, 0, 0, 0])[3] += 1

    event.listen(engine, "after_cursor_execute", medir)
