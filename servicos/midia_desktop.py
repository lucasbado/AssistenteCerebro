"""Leitura e conversão local de mídia nas pastas pessoais da Ollie."""
import json
import uuid
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from servicos.arquivos_pc import _caminho_operacao, parametros_arquivo, pastas_pessoais

IMAGENS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}
VIDEOS = {'.mp4', '.mov', '.webm', '.mkv', '.avi'}


def executar_midia(acao, parametro, pastas=None):
    nome, pasta, _ = parametros_arquivo('abrir_arquivo', json.loads(parametro))
    if not pasta or acao not in {'imagem_png', 'extrair_audio', 'quadro_video', 'ler_imagem', 'desenho_imagem', 'papel_parede'}:
        raise ValueError('Informe a ação, a pasta e o nome do arquivo.')
    caminho = _caminho_operacao((pastas or pastas_pessoais())[pasta], nome)
    tipos = IMAGENS if acao in {'imagem_png', 'ler_imagem', 'desenho_imagem', 'papel_parede'} else VIDEOS
    if caminho.suffix.lower() not in tipos or not caminho.is_file():
        raise ValueError('Confira o nome, a extensão e a pasta do arquivo.')
    if acao == 'papel_parede':
        import ctypes
        if not ctypes.windll.user32.SystemParametersInfoW(20, 0, str(caminho), 3):
            raise OSError('O Windows não aplicou o papel de parede.')
        return {'resposta': 'O Windows aplicou o papel de parede.'}
    if acao == 'ler_imagem':
        return ler_imagem(caminho)
    sufixo = {'imagem_png': '-convertida.png', 'desenho_imagem': '-desenho.png', 'quadro_video': '-quadro.png', 'extrair_audio': '-audio.mp3'}[acao]
    destino = caminho.with_name(caminho.stem + sufixo)
    with tempfile.TemporaryDirectory(dir=caminho.parent) as tmp:
        saida = Path(tmp) / destino.name
        if acao in {'imagem_png', 'desenho_imagem'}:
            from PIL import Image, ImageFilter, ImageOps
            with Image.open(caminho) as imagem:
                if acao == 'desenho_imagem':
                    linhas = imagem.convert('L').filter(ImageFilter.FIND_EDGES)
                    ImageOps.invert(ImageOps.autocontrast(linhas)).save(saida)
                else:
                    imagem.convert('RGBA').save(saida)
        else:
            ffmpeg = shutil.which('ffmpeg')
            if not ffmpeg:
                raise ValueError('O FFmpeg precisa estar instalado no PC.')
            formato = {'.mkv': 'matroska', '.webm': 'matroska', '.mov': 'mov', '.mp4': 'mov', '.avi': 'avi'}
            opcoes = ['-map', '0:a:0', '-vn', '-c:a', 'libmp3lame'] if acao == 'extrair_audio' else ['-map', '0:v:0', '-frames:v', '1']
            subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file', '-f', formato[caminho.suffix.lower()],
                            '-i', str(caminho), *opcoes, str(saida)], capture_output=True, timeout=180, check=True)
        if not saida.is_file() or not saida.stat().st_size:
            raise ValueError('A conversão terminou sem produzir o arquivo.')
        try:
            os.link(saida, destino)
        except FileExistsError:
            return {'resposta': f'{destino.name} já existe em {pasta}. Preservei o arquivo.'}
    return {'resposta': f'Salvei {destino.name} em {pasta}.'}


def _ocr(caminho, palavras=False):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'ler_imagem.ps1'
    proc = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-File', str(script), str(caminho),
                           *(['-Palavras'] if palavras else [])],
                          capture_output=True, encoding='utf-8', timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    if proc.returncode:
        raise ValueError('O reconhecimento de texto do Windows não conseguiu ler essa imagem.')
    return proc.stdout.strip()


def ler_imagem(caminho):
    return {'resposta': _ocr(caminho)[:3600] or 'Não identifiquei texto nessa imagem.'}

def ler_tela():
    from PIL import ImageGrab
    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / 'tela.png'
        with ImageGrab.grab() as imagem:
            imagem.save(caminho)
        return ler_imagem(caminho)


def marcar_texto_tela(alvo):
    from PIL import ImageDraw, ImageGrab
    from servicos.controle_casa import normalizar

    palavras = normalizar(alvo).split()
    if not palavras or len(alvo) > 120:
        raise ValueError('Indique um texto curto para localizar.')
    with tempfile.TemporaryDirectory() as tmp, ImageGrab.grab() as imagem:
        captura = Path(tmp) / 'tela.png'
        imagem.save(captura)
        achados = []
        for linha in json.loads(_ocr(captura, palavras=True)):
            itens = linha['palavras']
            nomes = [normalizar(item['texto']) for item in itens]
            for i in range(len(nomes) - len(palavras) + 1):
                if nomes[i:i + len(palavras)] == palavras:
                    achados.append(itens[i:i + len(palavras)])
        if len(achados) != 1:
            return {'resposta': 'Não localizei esse texto na tela.' if not achados else
                    'O texto aparece mais de uma vez. Inclua palavras vizinhas.'}
        itens = achados[0]
        caixa = (min(i['x'] for i in itens)-4, min(i['y'] for i in itens)-4,
                 max(i['x']+i['w'] for i in itens)+4, max(i['y']+i['h'] for i in itens)+4)
        ImageDraw.Draw(imagem).rectangle(caixa, outline='red', width=4)
        destino = pastas_pessoais()['Downloads'] / f'Ollie-marcacao-{uuid.uuid4().hex[:12]}.png'
        with destino.open('xb') as saida:
            imagem.save(saida, format='PNG')
        os.startfile(destino)
        return {'resposta': f'Marquei o texto na captura {destino.name} em Downloads.'}
