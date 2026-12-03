"""Identifica a entrada do Banana usada pelo Windows ou por um aplicativo."""
import re


def entrada_voicemeeter(nome):
    return {
        'voicemeeter input': 'ENTRADA4',
        'voicemeeter aux input': 'ENTRADA5',
    }.get((nome or '').split(' (', 1)[0].strip().casefold())


def escolher_entrada(app, padrao, sessoes):
    if app == 'sistema':
        return (padrao, '') if padrao else (None, 'audio_fora_do_mixer')
    apps = set(app.split('+'))
    achados = [(entrada, processos) for entrada, processos in sessoes if apps & processos]
    if not apps.issubset(set().union(*(processos for _, processos in achados))):
        return None, 'app_sem_sessao'
    if len(achados) != 1:
        return None, 'app_em_varias_saidas'
    entrada, processos = achados[0]
    if not entrada:
        return None, 'audio_fora_do_mixer'
    if processos - apps:
        return None, 'entrada_compartilhada'
    return entrada, ''


def descobrir_entrada(app):
    from psutil import AccessDenied, NoSuchProcess
    from pycaw.constants import DEVICE_STATE, EDataFlow
    from pycaw.pycaw import AudioSession, AudioUtilities, IAudioSessionControl2

    if app == 'sistema':
        dispositivo = AudioUtilities.GetSpeakers()
        return escolher_entrada(app, entrada_voicemeeter(dispositivo.FriendlyName if dispositivo else None), [])

    dispositivos = AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
    sessoes = []
    for dispositivo in dispositivos:
        enumerador = dispositivo.AudioSessionManager.GetSessionEnumerator()
        processos = set()
        for indice in range(enumerador.GetCount()):
            controle = enumerador.GetSession(indice)
            sessao = AudioSession(controle.QueryInterface(IAudioSessionControl2))
            if sessao.State == 2 or (sessao.ProcessId == 0 and sessao.State == 0):
                continue
            try:
                processo = sessao.Process
                nome = re.sub(r'\.exe$', '', processo.name().casefold()) if processo else ''
                if nome in {'discordcanary', 'discordptb'}:
                    nome = 'discord'
            except NoSuchProcess:
                continue
            except AccessDenied:
                nome = ''
            processos.add(nome)
        sessoes.append((entrada_voicemeeter(dispositivo.FriendlyName), processos))
    return escolher_entrada(app, None, sessoes)
