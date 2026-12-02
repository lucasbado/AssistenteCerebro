import json
import os
import shutil
import subprocess

import pytest
from PIL import Image

from servicos.midia_desktop import executar_midia


def test_conversao_publica_uma_copia_e_preserva_nome_existente(tmp_path):
    foto = tmp_path / 'Foto.jpg'
    Image.new('RGB', (40, 30), 'red').save(foto)
    pedido = json.dumps({'nome': foto.name, 'pasta': 'Downloads'})
    pastas = {'Downloads': tmp_path}
    assert 'Salvei' in executar_midia('imagem_png', pedido, pastas)['resposta']
    alvo = tmp_path / 'Foto-convertida.png'
    with Image.open(alvo) as imagem:
        assert imagem.size == (40, 30)
    assert 'já existe' in executar_midia('imagem_png', pedido, pastas)['resposta']
    with pytest.raises(ValueError):
        executar_midia('imagem_png', json.dumps({'nome': '../Foto.jpg', 'pasta': 'Downloads'}), pastas)


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg indisponível')
def test_extrai_audio_e_quadro_de_video_real(tmp_path):
    video = tmp_path / 'Clipe.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=32x24:d=1',
                    '-f', 'lavfi', '-i', 'sine=duration=1', '-shortest', str(video)], check=True)
    for acao in ['extrair_audio', 'quadro_video']:
        resposta = executar_midia(acao, json.dumps({'nome': video.name, 'pasta': 'Downloads'}), {'Downloads': tmp_path})
        assert 'Salvei' in resposta['resposta']
    assert (tmp_path / 'Clipe-audio.mp3').stat().st_size > 100
    with Image.open(tmp_path / 'Clipe-quadro.png') as imagem:
        assert imagem.size == (32, 24)

@pytest.mark.skipif(os.name != 'nt', reason='OCR do Windows')
def test_ocr_e_marcacao_de_tela_com_imagem_conhecida(tmp_path, monkeypatch):
    from PIL import ImageDraw, ImageFont, ImageGrab
    from servicos import midia_desktop

    imagem = Image.new('RGB', (640, 120), 'white')
    ImageDraw.Draw(imagem).text((20, 12), 'Ollie teste local', fill='black',
                               font=ImageFont.truetype('arial.ttf', 48))
    foto = tmp_path / 'nota.png'
    imagem.save(foto)
    assert 'teste local' in midia_desktop.ler_imagem(foto)['resposta']
    monkeypatch.setattr(ImageGrab, 'grab', imagem.copy)
    monkeypatch.setattr(midia_desktop, 'pastas_pessoais', lambda: {'Downloads': tmp_path})
    abertos = []
    monkeypatch.setattr(os, 'startfile', abertos.append)
    assert 'Marquei' in midia_desktop.marcar_texto_tela('teste local')['resposta']
    assert len(abertos) == 1
    with Image.open(abertos[0]) as marcada:
        assert any(cor == (255, 0, 0) for _, cor in marcada.getcolors(marcada.width * marcada.height))


def test_whatsapp_perfis_separados_e_rascunho_codificado(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit
    from servicos import contas_whatsapp

    edge = tmp_path / 'Microsoft/Edge/Application/msedge.exe'
    edge.parent.mkdir(parents=True)
    edge.touch()
    monkeypatch.setenv('ProgramFiles(x86)', str(tmp_path))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    chamadas = []
    monkeypatch.setattr(subprocess, 'Popen', lambda args, **kwargs: chamadas.append(args))
    for conta in ('pessoal', 'business'):
        contas_whatsapp.abrir_conta({'conta': conta, 'numero': '5511900000000', 'texto': 'Oi & tudo bem?'})
    assert chamadas[0][1] != chamadas[1][1]
    url = urlsplit(chamadas[0][-1].removeprefix('--app='))
    assert url.hostname == 'web.whatsapp.com'
    assert parse_qs(url.query)['text'] == ['Oi & tudo bem?']
    with pytest.raises(ValueError):
        contas_whatsapp.abrir_conta({'conta': '../outra'})
