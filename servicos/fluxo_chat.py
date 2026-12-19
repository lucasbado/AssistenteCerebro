"""Progressive replies for explicitly opted-in mobile conversations only."""
import asyncio
import json
import re
import logging
from contextvars import ContextVar

destino = ContextVar("destino_stream", default=None)
_inicio = re.compile(r'^\s*\{\s*"resposta"\s*:\s*(".*)', re.S)


def prefixo(raw):
    """Only decode the first JSON string. Never expose control fields or incomplete escapes."""
    match = _inicio.match(raw)
    if not match:
        return ""
    value = match[1]
    try:
        text, _ = json.JSONDecoder().raw_decode(value)
    except json.JSONDecodeError:
        try:
            text = json.loads(value + '"')
        except json.JSONDecodeError:
            return ""
    if any(0xd800 <= ord(c) <= 0xdfff for c in text):
        return ""
    return text.lstrip()


async def receber(stream, correlation):
    from api.websocket import central_alertas
    raw, last, usage = "", "", None
    start = asyncio.get_running_loop().time()
    next_send = start
    try:
        async for chunk in stream:
            usage = getattr(getattr(chunk, "x_groq", None), "usage", None) or getattr(chunk, "usage", None) or usage
            if not chunk.choices:
                continue
            raw += chunk.choices[0].delta.content or ""
            now = asyncio.get_running_loop().time()
            if now < next_send or len(raw) > 16000:
                continue
            text = prefixo(raw)
            if not text or text == last:
                continue
            try:
                ok = await asyncio.wait_for(central_alertas.enviar_comando_mobile({
                    "tipo_ws": "CHAT_PARTIAL", "correlacao_id": correlation, "texto": text
                }), .4)
            except Exception:
                ok = False
            if not last and ok:
                logging.getLogger(__name__).info("primeiro trecho ms=%.1f", (now-start)*1000)
            last = text
            next_send = now + (.10 if ok else 1.)
    finally:
        await stream.close()
    return raw, usage
