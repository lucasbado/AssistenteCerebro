"""Telemetria do VoiceMeeter Banana já aberto no PC."""
def conectar_mixer(voicemeeterlib):
    if not voicemeeterlib:
        raise RuntimeError('Biblioteca VoiceMeeter indisponível')
    vm = voicemeeterlib.api('banana')
    try:
        if vm.call(vm.bind_login, ok=(0, 1)) != 0 or vm.type != 'banana':
            raise RuntimeError('VoiceMeeter Banana precisa estar aberto')
    except Exception:
        try: vm.logout()
        except Exception: pass
        raise
    return vm


def snapshot_mixer():
    import voicemeeterlib

    vm = conectar_mixer(voicemeeterlib)
    try:
        estado = {}
        for canal in (3, 4):
            strip = f'Strip[{canal}]'
            estado[str(canal)] = {f'a{i}': int(vm.get(f'{strip}.A{i}')) for i in (1, 2, 3)}
            estado[str(canal)]['volume'] = max(0, min(100, int((vm.get(f'{strip}.Gain') + 60) / .72)))
        return {'audio_state': estado, 'mic_mute': int(vm.get('Strip[0].Mute'))}
    finally:
        vm.logout()
