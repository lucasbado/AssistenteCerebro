"""Baixa e valida a transcricao multilingue antes de ativa-la no PC."""
import argparse
import json
import os
from pathlib import Path

if __package__:
    from .transcricao import MODEL_NAME, MODEL_REPO, MODEL_REVISION, TURBO_NAME, TURBO_REPO, TURBO_REVISION, LocalTranscriber
else:
    from transcricao import MODEL_NAME, MODEL_REPO, MODEL_REVISION, TURBO_NAME, TURBO_REPO, TURBO_REVISION, LocalTranscriber

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / '.artifacts/wakeword'


def prepare(turbo=False, cuda_runtime=None):
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN'] = '1'
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    from huggingface_hub import snapshot_download
    name, repo, revision = (TURBO_NAME, TURBO_REPO, TURBO_REVISION) if turbo else (MODEL_NAME, MODEL_REPO, MODEL_REVISION)
    folder = WORK / 'modelos' / name
    snapshot_download(repo, revision=revision, token=False, local_dir=folder,
                      cache_dir=WORK / 'hf-cache',
                      allow_patterns=['config.json', 'model.bin', 'tokenizer.json', 'preprocessor_config.json', 'vocabulary.*'])
    decoder = LocalTranscriber(folder, 'cuda' if cuda_runtime else 'cpu', cuda_runtime)
    if decoder(bytes(16000 * 2)):
        raise RuntimeError('A verificacao de silencio produziu texto. O modelo nao foi ativado.')
    settings = WORK / 'desktop-speech.json'
    temporary = settings.with_suffix('.json.parcial')
    temporary.write_text(json.dumps({'engine': 'faster-whisper', 'repo': repo,
                                    'revision': revision, 'device': decoder.device, 'cuda_runtime': cuda_runtime,
                                    'compute_type': 'int8_float16' if decoder.device == 'cuda' else 'int8'}), encoding='utf-8')
    temporary.replace(settings)
    print('Transcricao multilingue local preparada. Reabra a Ollie no PC.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--turbo', action='store_true')
    parser.add_argument('--cuda-runtime')
    args = parser.parse_args()
    prepare(args.turbo, args.cuda_runtime)
