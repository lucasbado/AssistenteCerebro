import json

from PIL import Image

from servicos import visao_desktop


def test_descricao_de_imagem_envia_apenas_jpeg_reduzido(tmp_path, monkeypatch):
    imagem = tmp_path / 'painel.png'
    Image.new('RGB', (2400, 1200), 'blue').save(imagem)
    monkeypatch.setattr(visao_desktop, '_chave', lambda: 'chave-de-teste')
    capturas = []

    def gerar(dados):
        capturas.append(dados)
        return 'Um painel azul.'

    resultado = visao_desktop.executar('visao_imagem',
        json.dumps({'nome': imagem.name, 'pasta': 'Downloads'}),
        pastas={'Downloads': tmp_path}, gerar=gerar)
    assert 'painel azul' in resultado['resposta']
    assert capturas[0].startswith(b'\xff\xd8')
    with Image.open(__import__('io').BytesIO(capturas[0])) as enviada:
        assert enviada.width <= 2048


def test_visao_rejeita_caminho_fora_das_pastas(tmp_path):
    try:
        visao_desktop.executar('visao_imagem',
            json.dumps({'nome': '../segredo.png', 'pasta': 'Downloads'}),
            pastas={'Downloads': tmp_path}, gerar=lambda _: 'x')
    except ValueError:
        pass
    else:
        raise AssertionError('Caminho fora da pasta foi aceito.')
