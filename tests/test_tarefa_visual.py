import pytest

from servicos.tarefa_visual import executar


def test_tarefa_visual_so_avanca_apos_confirmacao():
    chamadas = []

    def acionar(_foco, alvo):
        chamadas.append(alvo['nome'])
        return {'estado': 'mudanca_observada' if len(chamadas) == 1 else 'enviada_sem_confirmacao'}

    pedido = {'passos': [
        'clique no botão Conversa da janela Ollie',
        'clique no botão Computador da janela Ollie',
        'clique no botão Mensagens da janela Ollie',
    ]}
    resposta = executar(pedido, foco=object(), acionar=acionar)
    assert chamadas == ['Conversa', 'Computador']
    assert resposta['concluidos'] == 1
    assert 'Parei aqui' in resposta['resposta']


def test_tarefa_visual_rejeita_comando_fora_da_interface():
    with pytest.raises(ValueError):
        executar({'passos': ['clique no botão Conversa da janela Ollie', 'desligue o PC']})
