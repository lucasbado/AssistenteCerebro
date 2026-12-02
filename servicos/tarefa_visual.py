"""Executa passos explícitos de interface e para ao primeiro resultado incerto."""
from servicos.interface_pc import (
    acionar_controle, observar_interface, parametros_acionar_controle,
)
from servicos.foco_janelas import FocoJanelas
from servicos.ordens_pc import interpretar_ordem_pc
from servicos.respostas_acoes import _resposta_acionamento, _resposta_interface

CONFIRMADOS = {'aba_selecionada', 'aba_ja_selecionada', 'mudanca_observada'}


def executar(pedido, foco=None, acionar=acionar_controle, observar=observar_interface):
    if not isinstance(pedido, dict) or set(pedido) != {'passos'}:
        raise ValueError('Indique os passos da tarefa visual.')
    passos = pedido['passos']
    if (not isinstance(passos, list) or not 2 <= len(passos) <= 3
            or any(not isinstance(p, str) or not 5 <= len(p) <= 240 for p in passos)):
        raise ValueError('Indique de dois a três passos curtos.')
    ordens = [interpretar_ordem_pc(p) for p in passos]
    if any(not ordem or ordem[0] not in {'acionar_controle', 'listar_controles'} for ordem in ordens):
        raise ValueError('Use apenas botões, abas e leitura de controles de uma janela.')
    foco = foco or FocoJanelas()
    respostas = []
    for indice, (comando, parametro) in enumerate(ordens, 1):
        if comando == 'acionar_controle':
            resultado = acionar(foco, parametros_acionar_controle(parametro))
            confirmado = resultado.get('estado') in CONFIRMADOS
            resposta = _resposta_acionamento(resultado)
        else:
            resultado = observar(foco, parametro)
            confirmado = resultado.get('estado') == 'lida'
            resposta = _resposta_interface(resultado)
        respostas.append(f'Passo {indice}: {resposta}')
        if not confirmado:
            respostas.append('Parei aqui para não executar o próximo passo sem confirmação.')
            break
    return {'resposta': '\n'.join(respostas), 'concluidos': indice if confirmado else indice - 1,
            'total': len(ordens)}
