"""Explicit, resumable-at-file-boundaries download of pinned public speech weights."""

import argparse
import hashlib
import shutil
import urllib.request
from pathlib import Path

from ..core.config import Settings


WHISPER_MODELS = {
    'tiny': ('d90ca5fe260221311c53c58e660288d3deb8d356', 100_000_000),
    'base': ('ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66', 180_000_000),
    'small': ('536b0662742c02347bc0e980a01041f333bce120', 550_000_000),
    'medium': ('08e178d48790749d25932bbc082711ddcfdfbc4f', 1_650_000_000),
}
PIPER_REVISION = '8906ee338f2b6ae9049217f711d93875525f4eb6'
PIPER_VOICES = {
    'en_US-joe-medium': 'en/en_US/joe/medium',
    'ar_JO-clartts-medium': 'ar/ar_JO/clartts/medium',
}
WHISPER_FILES = ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')
BASE_SHA256 = 'd01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9'


def download(url: str, target: Path, expected_sha256: str | None = None) -> None:
    if target.is_file() and target.stat().st_size > 0:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + '.part')
    print(f'Downloading {target.name}', flush=True)
    request = urllib.request.Request(url + '?download=true', headers={'User-Agent': 'VoiceOps-AI/2.0'})
    try:
        with urllib.request.urlopen(request, timeout=90) as response, partial.open('wb') as output:
            sha256 = hashlib.sha256()
            for block in iter(lambda: response.read(1024 * 1024), b''):
                sha256.update(block)
                output.write(block)
            declared_length = response.headers.get('Content-Length')
        size = partial.stat().st_size
        if not size or (declared_length and size != int(declared_length)):
            raise RuntimeError(f'Incomplete download for {target.name}. Retry model setup.')
        # A pinned LFS digest takes precedence over transport-specific Xet ETags.
        tag = expected_sha256 or response.headers.get('ETag', '').strip('"')
        if len(tag) == 64 and sha256.hexdigest() != tag:
            raise RuntimeError(f'Checksum mismatch for {target.name}. Retry model setup.')
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def provision(root: Path, whisper: str, *, skip_whisper: bool = False, skip_piper: bool = False) -> None:
    root.mkdir(parents=True, exist_ok=True)
    if not skip_whisper:
        if whisper not in WHISPER_MODELS:
            raise SystemExit('Automatic setup supports multilingual tiny, base, small and medium. Install other models manually.')
        revision, estimate = WHISPER_MODELS[whisper]
        directory = root / 'whisper' / whisper
        if not (directory / 'model.bin').is_file() and shutil.disk_usage(root).free < estimate:
            raise SystemExit(f'Insufficient disk space for Whisper {whisper}. Free {estimate / 1e9:.2f} GB first.')
        for filename in WHISPER_FILES:
            expected = BASE_SHA256 if (whisper, filename) == ('base', 'model.bin') else None
            download(f'https://huggingface.co/Systran/faster-whisper-{whisper}/resolve/{revision}/{filename}',
                     directory / filename, expected)
    if not skip_piper:
        folder = root / 'piper'
        for voice, path in PIPER_VOICES.items():
            base = f'https://huggingface.co/rhasspy/piper-voices/resolve/{PIPER_REVISION}/{path}'
            for filename in (f'{voice}.onnx', f'{voice}.onnx.json', 'MODEL_CARD'):
                target = folder / (f'{voice}.MODEL_CARD' if filename == 'MODEL_CARD' else filename)
                download(f'{base}/{filename}', target)


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models-dir', type=Path, default=settings.models_dir)
    parser.add_argument('--whisper-model', default=settings.whisper_model, choices=tuple(WHISPER_MODELS))
    parser.add_argument('--skip-whisper', action='store_true')
    parser.add_argument('--skip-piper', action='store_true')
    args = parser.parse_args()
    provision(args.models_dir, args.whisper_model, skip_whisper=args.skip_whisper, skip_piper=args.skip_piper)
    print(f'Speech models ready under {args.models_dir}', flush=True)


if __name__ == '__main__':
    main()
