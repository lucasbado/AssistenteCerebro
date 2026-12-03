"""Inventário local de entradas de instalação registradas pelo Windows."""
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

COMANDOS_INVENTARIO = {'inventario_programas', 'historico_programas'}


def coletar_programas():
    import winreg

    chave = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    dados = {}
    for hive, escopo in ((winreg.HKEY_LOCAL_MACHINE, 'PC'), (winreg.HKEY_CURRENT_USER, 'Usuário')):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                raiz = winreg.OpenKey(hive, chave, 0, winreg.KEY_READ | view)
            except FileNotFoundError:
                continue
            with raiz:
                for index in range(winreg.QueryInfoKey(raiz)[0]):
                    try:
                        sub = winreg.EnumKey(raiz, index)
                        with winreg.OpenKey(raiz, sub) as app:
                            def valor(campo):
                                try:
                                    return winreg.QueryValueEx(app, campo)[0]
                                except FileNotFoundError:
                                    return ''
                            nome = valor('DisplayName')
                            if not isinstance(nome, str) or not nome.strip() or valor('SystemComponent') == 1:
                                continue
                            local = valor('InstallLocation')
                            dados[f'{escopo}:{view}:{sub}'] = (
                                nome.strip(), os.path.expandvars(str(local or '')).strip(' "'),
                                str(valor('InstallDate') or ''), str(valor('DisplayVersion') or ''),
                            )
                    except FileNotFoundError:
                        continue
    return dados


def consultar_programas(comando, termo):
    if not isinstance(termo, str) or len(termo) > 160:
        raise ValueError('Informe um nome de programa de até 160 caracteres.')
    pasta = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'Ollie'
    pasta.mkdir(parents=True, exist_ok=True)
    agora = datetime.now().astimezone().isoformat(timespec='seconds')
    from contextlib import closing
    with closing(sqlite3.connect(pasta / 'inventario_pc.sqlite3')) as banco, banco:
        banco.execute('CREATE TABLE IF NOT EXISTS atual (id TEXT PRIMARY KEY, nome TEXT, local TEXT, data TEXT, versao TEXT)')
        banco.execute('CREATE TABLE IF NOT EXISTS mudancas (nome TEXT, tipo TEXT, observado TEXT)')
        banco.execute('BEGIN IMMEDIATE')
        atual = coletar_programas()
        anterior = {row[0]: tuple(row[1:]) for row in banco.execute('SELECT * FROM atual')}
        if anterior:
            banco.executemany('INSERT INTO mudancas VALUES (?, ?, ?)', [
                (dados[0], tipo, agora)
                for origem, destino, tipo in ((atual, anterior, 'apareceu'), (anterior, atual, 'sumiu'))
                for chave, dados in origem.items() if chave not in destino
            ] + [(atual[k][0], 'mudou de versão', agora) for k in atual.keys() & anterior.keys()
                 if atual[k][3] and anterior[k][3] and atual[k][3] != anterior[k][3]])
        banco.execute('DELETE FROM atual')
        banco.executemany('INSERT INTO atual VALUES (?, ?, ?, ?, ?)', [(k, *v) for k, v in atual.items()])
        if comando == 'historico_programas':
            linhas = banco.execute('SELECT DISTINCT nome, tipo, observado FROM mudancas ORDER BY observado DESC').fetchall()
        else:
            linhas = sorted(set(atual.values()), key=lambda row: row[0].casefold())
    linhas = [list(row) for row in linhas if termo.casefold().strip() in row[0].casefold()]
    return {'programas': linhas[:10], 'total': len(linhas)}


if __name__ == '__main__':
    consultar_programas('inventario_programas', '')
