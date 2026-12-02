"""Executa verificações fixas do projeto Ollie, sem aceitar comandos arbitrários."""
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TESTES_PYTHON = (
    'tests/test_ferramentas_pc.py', 'tests/test_midia_desktop.py',
    'tests/test_tarefa_visual.py', 'tests/test_visao_desktop.py',
    'tests/test_video_youtube.py',
)


def _executar(comando, pasta, *, runner=subprocess.run):
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    try:
        proc = runner(comando, cwd=pasta, capture_output=True, text=True,
                      encoding='utf-8', errors='replace', timeout=90,
                      creationflags=flags)
    except subprocess.TimeoutExpired:
        return False, 'Tempo limite de 90 segundos excedido.'
    except OSError as exc:
        return False, f'Não foi possível iniciar a verificação: {exc}'
    linhas = (proc.stdout + '\n' + proc.stderr).strip().splitlines()
    resumo = next((linha for linha in reversed(linhas) if ' passed' in linha or ' failed' in linha or 'pass ' in linha), '')
    return proc.returncode == 0, (resumo or '\n'.join(linhas[-4:]))[:500]


def executar(runner=subprocess.run):
    checks = [
        ('Python', [sys.executable, '-m', 'pytest', *TESTES_PYTHON, '-q'], RAIZ),
        ('Desktop', ['npm.cmd' if os.name == 'nt' else 'npm', 'test'], RAIZ / 'ollie-master-next'),
    ]
    resultados = []
    for nome, comando, pasta in checks:
        passou, resumo = _executar(comando, pasta, runner=runner)
        resultados.append(f'{nome}: {"passou" if passou else "falhou"} — {resumo}')
    return {'resposta': 'Verificação da Ollie\n' + '\n'.join(resultados)}
