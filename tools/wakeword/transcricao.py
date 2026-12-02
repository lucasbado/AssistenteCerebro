"""Transcricao de comandos em memoria; sem rede, servidor ou execucao de acoes."""
import json
import os
from pathlib import Path
import queue
import re
import threading

MODEL_NAME = 'faster-whisper-small'
MODEL_REPO = 'Systran/faster-whisper-small'
MODEL_REVISION = '536b0662742c02347bc0e980a01041f333bce120'
TURBO_NAME = 'faster-whisper-large-v3-turbo'
TURBO_REPO = 'mobiuslabsgmbh/faster-whisper-large-v3-turbo'
TURBO_REVISION = '0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf'
HOTWORDS = 'Ollie, janelas, configurações, Windows, WhatsApp, HBO Max, Prime Video, Valorant, YouTube, Spotify, Voicemeeter Banana, A1, A2, A3, B1, B2, dB'


def clean_text(text):
    # So remove a chamada conhecida. Nunca acrescenta verbos ou remove negacoes.
    text = re.sub(r'^(?:(?:ei|hey)[,\s]+)?(?:ollie|olly|oli)\b[\s,.:!?-]*', '', str(text).strip(), flags=re.I).strip()
    # STT pode omitir a preposicao em "abre Valorant PC". Mantem verbo, nome e
    # destino falados; apenas restaura a ligacao gramatical do pedido explicito.
    match = re.fullmatch(r'((?:pode )?(?:abre|abra|abrir|inicie|inicia)\s+.+?)\s+(pc|computador|celular|telefone)([.!?]*)', text, re.I)
    if match and not re.search(r'\b(?:no|pelo|pro|para o|ou|e)\s*$', match[1], re.I):
        text = f'{match[1]} no {match[2]}{match[3]}'
    return text


class LocalTranscriber:
    def __init__(self, folder, device='cpu', cuda_runtime=None):
        self.folder = folder
        self.device = device
        if cuda_runtime and device == 'cuda' and os.name == 'nt' and Path(cuda_runtime).is_dir():
            os.environ['PATH'] = str(cuda_runtime) + os.pathsep + os.environ.get('PATH', '')
        try:
            self._load()
        except RuntimeError:
            if device != 'cuda':
                raise
            self.device = 'cpu'
            self._load()

    def _load(self):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(str(self.folder), device=self.device,
                                  compute_type='int8_float16' if self.device == 'cuda' else 'int8',
                                  cpu_threads=4, local_files_only=True)

    def __call__(self, pcm):
        import numpy as np
        samples = np.frombuffer(pcm, dtype='<i2').astype(np.float32) / 32768
        if not samples.size:
            return ''
        try:
            return self._decode(samples)
        except RuntimeError:
            if getattr(self, 'device', 'cpu') != 'cuda':
                raise
            self.device = 'cpu'
            self._load()
            return self._decode(samples)

    def _decode(self, samples):
        segments, _ = self.model.transcribe(samples, language='pt', beam_size=5,
            condition_on_previous_text=False, vad_filter=True,
            hotwords=HOTWORDS, max_new_tokens=256,
            vad_parameters={'threshold': .35, 'speech_pad_ms': 300, 'min_speech_duration_ms': 80})
        return clean_text(' '.join(segment.text for segment in segments))


def load_transcriber(work):
    settings = Path(work) / 'desktop-speech.json'
    if not settings.exists():
        return None  # Instalacoes antigas continuam com Vosk ate prepararem o novo modelo.
    config = json.loads(settings.read_text(encoding='utf-8'))
    if config.get('engine') != 'faster-whisper':
        raise ValueError('Reconhecedor local desconhecido. Prepare novamente a transcricao do PC.')
    repo = config.get('repo', MODEL_REPO)
    if repo not in {MODEL_REPO, TURBO_REPO}:
        raise ValueError('Modelo de transcrição desconhecido.')
    folder = Path(work) / 'modelos' / (TURBO_NAME if repo == TURBO_REPO else MODEL_NAME)
    if not (folder / 'model.bin').is_file():
        raise ValueError('Modelo de transcricao ausente. Execute preparar_transcricao.py primeiro.')
    return LocalTranscriber(folder, config.get('device', 'cpu'), config.get('cuda_runtime'))


class TranscriptionJobs:
    """Uma thread de inferencia. Cancelamento nao bloqueia ACKs do microfone."""
    def __init__(self, decode):
        self.decode = decode
        self.pending = queue.Queue(maxsize=1)
        self.results = queue.Queue()
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, revision, pcm):
        # So a ultima captura que ainda nao iniciou merece processamento.
        try:
            self.pending.get_nowait()
        except queue.Empty:
            pass
        self.pending.put_nowait((revision, pcm))

    def _run(self):
        while True:
            revision, pcm = self.pending.get()
            try:
                self.results.put((revision, self.decode(pcm), False))
            except Exception:
                self.results.put((revision, '', True))

    def poll(self):
        while True:
            try:
                yield self.results.get_nowait()
            except queue.Empty:
                return
