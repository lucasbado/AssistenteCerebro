"""Abre o WhatsApp Web em um perfil local específico da Ollie."""
import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlencode


def abrir_conta(pedido):
    conta = pedido.get('conta')
    if conta not in ('pessoal', 'business'):
        raise ValueError('Escolha a conta pessoal ou Business.')
    url = 'https://web.whatsapp.com/'
    if 'numero' in pedido or 'texto' in pedido:
        numero, texto = pedido.get('numero'), pedido.get('texto')
        if not isinstance(numero, str) or not re.fullmatch(r'[1-9][0-9]{7,14}', numero):
            raise ValueError('Número internacional inválido.')
        if not isinstance(texto, str) or not texto.strip() or len(texto.encode('utf-16-le')) > 4000:
            raise ValueError('Texto inválido.')
        url += 'send?' + urlencode({'phone': numero, 'text': texto})
    bases = [Path(os.environ[key]) for key in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA') if key in os.environ]
    edge = next((p for base in bases if (p := base / 'Microsoft/Edge/Application/msedge.exe').is_file()), None)
    if edge is None:
        raise RuntimeError('Instale o Microsoft Edge para usar perfis separados.')
    perfil = Path(os.environ['LOCALAPPDATA']) / 'Ollie' / 'WhatsApp' / conta
    subprocess.Popen([str(edge), '--user-data-dir=' + str(perfil), '--no-first-run', '--app=' + url],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {'status': 'abertura_solicitada'}
