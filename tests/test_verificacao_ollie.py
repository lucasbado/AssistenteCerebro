from types import SimpleNamespace

from servicos.verificacao_ollie import executar


def test_verificacao_usa_apenas_comandos_fixos_e_resume_falhas():
    chamadas = []

    def runner(comando, **kwargs):
        chamadas.append(comando)
        return (SimpleNamespace(returncode=0, stdout='42 passed in 1s', stderr='')
                if len(chamadas) == 1 else
                SimpleNamespace(returncode=1, stdout='ℹ fail 1', stderr='erro de teste'))

    resultado = executar(runner=runner)['resposta']
    assert chamadas[0][1:3] == ['-m', 'pytest']
    assert chamadas[1][-1] == 'test'
    assert 'Python: passou' in resultado
    assert 'Desktop: falhou' in resultado
