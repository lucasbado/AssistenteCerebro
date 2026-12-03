"""Pedido local com rota confirmada e retomada explícita da sessão de mídia."""
import json
import os
import re
import subprocess
import uuid

from servicos.controle_casa import normalizar

PEDIDO = re.compile(
    r'(?:(?:eu )?(?:so )?quero )?(?:mude|mudar|mova|mover|troque|trocar) (?:o )?'
    r'(?P<canal>primeiro canal|canal 1|principal)(?: do voicemeeter)? (?:para|pra|pro) (?:o |a )?'
    r'(?:a3|tv|samsung) e (?:depois )?(?:da|dar|de) play(?: (?:no|na) (?P<player>.+))?'
)
_POWERSHELL = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$bridge = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Length -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-Operation($operation, [type]$type) {
  $task = $bridge.MakeGenericMethod($type).Invoke($null, @($operation))
  if (!$task.Wait(3500)) { throw 'Tempo de espera da sessão de mídia excedido' }
  $task.Result
}
$manager = Wait-Operation ($managerType::RequestAsync()) $managerType
if ($env:OLLIE_MEDIA_PLAYER -eq 'spotify') {
  $session = $null
  for ($attempt = 0; $attempt -lt 10 -and !$session; $attempt++) {
    $session = $manager.GetSessions() | Where-Object { $_.SourceAppUserModelId -match 'spotify' } | Select-Object -First 1
    if (!$session) { Start-Sleep -Milliseconds 400 }
  }
} else {
  $session = $manager.GetCurrentSession()
}
if (!$session) { @{status='sem_player'} | ConvertTo-Json -Compress; exit }
if ($session.GetPlaybackInfo().PlaybackStatus.ToString() -eq 'Playing') {
  @{status='ja_tocando'} | ConvertTo-Json -Compress; exit
}
$ok = Wait-Operation ($session.TryPlayAsync()) ([bool])
@{status=$(if ($ok) {'aceito'} else {'recusado'})} | ConvertTo-Json -Compress
"""


def retomar_sessao(player=""):
    if player not in {"", "spotify"}:
        raise ValueError("Player desconhecido.")
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', _POWERSHELL],
        capture_output=True, text=True, timeout=15, check=True,
        env={**os.environ, "OLLIE_MEDIA_PLAYER": player},
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    return json.loads(result.stdout)['status']


def mover_e_retomar(texto, service=None):
    match = PEDIDO.fullmatch(normalizar(texto).rstrip('.!? '))
    if not match:
        return None
    player = match['player']
    if player and not re.fullmatch(r'(?:player(?: atual)?|video(?: pausado)?|que (?:esta|ta) pausado|que estiver pausado)', player):
        return 'Use “dar play no player atual” para retomar a sessão de mídia que o Windows está usando.'
    from servicos.controle_audio import executar_audio
    principal = match['canal'] == 'principal'
    canal = 'Principal' if principal else 'primeiro canal'
    audio = executar_audio({'id_comando': str(uuid.uuid4()), 'operacao': 'mover_rota_mixer',
                              'alvo': 'ENTRADA4' if principal else 'ENTRADA1', 'rota': 'A3'}, service)
    if audio.get('status') not in {'concluido', 'sem_alteracao'}:
        return f'Não confirmei a troca do canal {canal} para A3. O player ficou como estava.'
    prefixo = f'O canal {canal} está na saída A3.'
    try:
        status = retomar_sessao()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        status = 'indisponivel'
    resposta = {
        'aceito': 'O player aceitou o comando de reproduzir.',
        'ja_tocando': 'O player atual já estava tocando.',
        'sem_player': 'Não encontrei uma sessão de mídia no Windows.',
        'recusado': 'O player atual recusou a reprodução.',
    }.get(status, 'Não consegui confirmar a retomada do player.')
    return f'{prefixo} {resposta}'
