"""Controla o motor isolado da secretária a partir do desktop Ollie."""
import json
import os
import secrets
import subprocess
import sys
import time

from servicos.secretaria import config


def executar(pedido):
    acao = pedido.get('acao')
    if acao == 'estado':
        return {'config': config.carregar(), 'rodando': config.motor_rodando(),
                'motor': config.comando('estado') if config.motor_rodando() else None,
                'recados': config.ultimos_recados(5)}
    if acao == 'salvar':
        conta, modo = pedido.get('conta'), pedido.get('modo')
        if conta not in {'pessoal', 'business'} or modo not in {'perguntar', 'sempre', 'so_avisar'}:
            raise ValueError('Conta ou modo inválido.')
        rodando = config.motor_rodando()
        atual = config.carregar().get('conta')
        if rodando and conta != atual:
            config.fechar_motor()
            rodando = False
        cfg = config.salvar({'modo': modo, 'conta': conta, 'consultar_dono': False, 'navegador': 'edge',
                             'ligada': rodando})
        if rodando:
            config.comando('recarregar')
        return {'config': cfg,
                'conta': conta}
    if acao == 'iniciar':
        conta = pedido.get('conta')
        if conta not in {'pessoal', 'business'}:
            raise ValueError('Escolha uma conta.')
        if config.motor_rodando():
            if config.carregar().get('conta') == conta:
                return {'rodando': True, 'motor': config.comando('estado')}
            config.fechar_motor()
        config.salvar({'ligada': True, 'consultar_dono': False, 'navegador': 'edge', 'conta': conta})
        config.garantir_pastas()
        perfil = str(config.pasta_navegador())
        flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        subprocess.Popen([sys.executable, str(config.MOTOR), '--navegador', 'edge',
                          '--perfil', perfil, '--token', secrets.token_hex(16)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags)
        for _ in range(30):
            if config.motor_rodando():
                return {'rodando': True, 'motor': config.comando('estado')}
            time.sleep(.2)
        return {'rodando': False, 'erro': 'O motor não iniciou. Confira o registro local.'}
    if acao == 'mostrar':
        return config.comando('mostrar')
    if acao == 'parar':
        config.salvar({'ligada': False})
        return {'parado': config.fechar_motor()}
    if acao == 'decidir' and pedido.get('decisao') in {'atender', 'recusar', 'eu_atendo'}:
        decisao = {'atender': 'secretaria', 'eu_atendo': 'dono',
                   'recusar': 'recusar'}[pedido['decisao']]
        return config.comando('decidir', {'id': pedido.get('id'), 'decisao': decisao})
    raise ValueError('Ação desconhecida.')
