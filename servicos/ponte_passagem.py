"""Relé privado de rascunhos entre as duas sessões registradas da Ollie."""
from time import monotonic
from uuid import UUID


class PontePassagem:
    prazo = 30

    def __init__(self):
        self.pendentes = {}

    async def receber(self, origem, destino, msg, enviar):
        agora = monotonic()
        for key, registro in tuple(self.pendentes.items()):
            if registro[2] <= agora:
                self.pendentes.pop(key)
        try:
            chave = str(UUID(msg.get('id', '')))
        except (ValueError, TypeError, AttributeError):
            return
        if msg['tipo_ws'] == 'PASSAGEM_RECEBIDA':
            registro = self.pendentes.get(chave)
            if registro and registro[1] is origem and registro[0] is destino:
                self.pendentes.pop(chave)
                await enviar(destino, {'tipo_ws': 'PASSAGEM_STATUS', 'id': chave, 'status': 'recebida'})
            return
        texto = msg.get('rascunho')
        if not isinstance(texto, str) or not texto.strip() or len(texto) > 2000:
            await enviar(origem, {'tipo_ws': 'PASSAGEM_STATUS', 'id': chave, 'status': 'invalida'})
            return
        if destino is None or chave in self.pendentes or any(p[0] is origem for p in self.pendentes.values()):
            await enviar(origem, {'tipo_ws': 'PASSAGEM_STATUS', 'id': chave, 'status': 'indisponivel'})
            return
        self.pendentes[chave] = (origem, destino, agora + self.prazo)
        if not await enviar(destino, {'tipo_ws': 'PASSAGEM_OFERTA', 'id': chave, 'rascunho': texto}):
            self.pendentes.pop(chave, None)
            await enviar(origem, {'tipo_ws': 'PASSAGEM_STATUS', 'id': chave, 'status': 'indisponivel'})

    def desconectar(self, socket):
        for chave, registro in tuple(self.pendentes.items()):
            if socket is registro[0] or socket is registro[1]:
                self.pendentes.pop(chave, None)
