"""Drive the running localhost API with real Piper-generated English and Arabic speech."""

import argparse
import asyncio
import base64
import io
import json
import re
import time
import unicodedata
import wave
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
from websockets.asyncio.client import connect

from backend.app.audio.speech import SpeechService
from backend.app.audio.vad import RATE
from backend.app.core.config import Settings


PROMPTS = {
    'en': 'How much is a dental consultation?',
    'ar': 'كَمْ تَبْلُغُ تَكْلِفَةُ اسْتِشَارَةِ الأَسْنَانِ؟',
}


def pcm16(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), 'rb') as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError('Expected a mono PCM16 fixture from Piper.')
        ratio = audio.getframerate() / RATE
        samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype='<i2')
    target_indices = np.arange(round(samples.size / ratio)) * ratio
    mono = np.interp(target_indices, np.arange(samples.size), samples).astype('<i2')
    return mono.tobytes()


async def run_turn(http, ws_url: str, language: str, pcm: bytes, mode: str, keep: bool, model: str | None) -> dict:
    contact = f'demo-bench-{language}'
    start = await http.post('/api/conversations', json={'agent_id': 'clinic-reception', 'contact_id': contact,
                                                       'language': 'auto', 'voice': 'auto', 'model': model})
    start.raise_for_status()
    session = start.json()
    sid, token = session['id'], session['token']
    row = {'language': language, 'mode': mode, 'input': PROMPTS[language], 'model': session['model'],
           'audio_clips': 0, 'wav_seconds': 0.0, 'errors': []}
    try:
        async with asyncio.timeout(180), connect(
            f'{ws_url}/api/voice/{sid}', subprotocols=['voiceops', f'token.{token}'],
            max_size=2_000_000, proxy=None,
        ) as ws:
            ready = json.loads(await ws.recv())
            if ready['type'] != 'ready':
                raise RuntimeError('Voice socket did not acknowledge start.')
            if mode == 'handsfree':
                await ws.send(json.dumps({'type': 'configure', 'mode': mode}))
            else:
                await ws.send(json.dumps({'type': 'record_start'}))
            for offset in range(0, len(pcm), 1280):
                chunk = pcm[offset:offset + 1280]
                await ws.send(chunk)
                if mode == 'handsfree':
                    await asyncio.sleep(len(chunk) / (RATE * 2))
            sent = time.perf_counter()
            if mode == 'handsfree':
                for _ in range(24):
                    await ws.send(bytes(1280))
                    await asyncio.sleep(0.04)
            else:
                await ws.send(json.dumps({'type': 'record_end'}))
            started = False
            async for wire in ws:
                event = json.loads(wire)
                kind = event['type']
                if kind == 'state' and event.get('state') in {'recording', 'transcribing', 'thinking', 'speaking'}:
                    started = True
                if kind == 'transcript':
                    row.update(transcript=event['text'], detected=event['language'])
                elif kind == 'final':
                    row.update(answer=event['text'], response_language=event['language'],
                               sources=[source['filename'] for source in event.get('sources', [])])
                elif kind == 'audio':
                    binary = base64.b64decode(event['audio'], validate=True)
                    with wave.open(io.BytesIO(binary), 'rb') as clip:
                        frames = clip.getnframes()
                        samples = np.frombuffer(clip.readframes(frames), dtype='<i2')
                        if not samples.size or int(np.max(np.abs(samples.astype('int32')))) < 10:
                            raise RuntimeError('Piper returned a silent audio chunk.')
                        row['wav_seconds'] += frames / clip.getframerate()
                    if not row['audio_clips']:
                        row['client_first_audio_ms'] = round((time.perf_counter() - sent) * 1000, 1)
                        row['audio_before_final'] = 'answer' not in row
                    row['audio_clips'] += 1
                elif kind == 'metrics':
                    row.update(event['metrics'])
                elif kind == 'error':
                    row['errors'].append(event['message'])
                if started and kind == 'state' and event.get('state') in {'idle', 'listening'}:
                    break
    finally:
        end = await http.post(f'/api/conversations/{sid}/end', json={'token': token})
        end.raise_for_status()
        if not keep:
            deleted = await http.delete(f'/api/conversations/{sid}')
            deleted.raise_for_status()
    row['wav_seconds'] = round(row['wav_seconds'], 2)
    answer = ''.join(str(unicodedata.decimal(character)) if character.isdecimal() else character
                     for character in row.get('answer', '')).lower()
    correct_amount = re.search(r'(?<!\d)150(?!\d)', answer) or any(
        amount in answer for amount in ('one hundred fifty', 'one hundred and fifty', 'مئة وخمسون', 'مائة وخمسون')
    )
    correct_currency = any(currency in answer for currency in ('sar', 'riyal', 'ريال'))
    row['passed'] = (row.get('detected') == language and row.get('response_language') == language
                     and row.get('audio_clips', 0) > 0 and 'dental-fees.md' in row.get('sources', [])
                     and bool(correct_amount) and correct_currency
                     and not row['errors'])
    return row


async def run(args) -> int:
    url = urlsplit(args.url)
    if url.scheme != 'http' or url.hostname not in {'127.0.0.1', 'localhost', '::1'}:
        raise SystemExit('Benchmark accepts a localhost URL only.')
    speech = SpeechService(Settings())
    fixtures = {}
    for lang, phrase in PROMPTS.items():
        fixtures[lang] = pcm16(await speech.synthesize(phrase, lang))
    del speech
    samples = []
    ws_url = f'ws://{url.netloc}'
    async with httpx.AsyncClient(base_url=args.url, timeout=30, trust_env=False) as http:
        for language in PROMPTS:
            contact_id = f'demo-bench-{language}'
            contacts = await http.get('/api/contacts')
            contacts.raise_for_status()
            if not any(contact['id'] == contact_id for contact in contacts.json()):
                created = await http.post('/api/contacts', json={'id': contact_id, 'name': f'Voice benchmark {language}',
                                                                'language': language, 'tags': ['Benchmark']})
                created.raise_for_status()
        for index in range(args.warmup + args.runs):
            for language in PROMPTS:
                row = await run_turn(http, ws_url, language, fixtures[language], args.mode,
                                     args.keep_conversations, args.model)
                row['warmup'] = index < args.warmup
                samples.append(row)
                print(json.dumps(row, ensure_ascii=False), flush=True)
    summary = {}
    for key in ('stt_ms', 'rag_ms', 'llm_first_token_ms', 'llm_tokens_per_second', 'tts_ms', 'first_audio_ms',
                'client_first_audio_ms', 'end_to_end_ms', 'turn_ms'):
        values = [row[key] for row in samples if not row['warmup'] and row['passed'] and key in row]
        if values:
            summary[key] = {'n': len(values), 'p50': round(float(np.percentile(values, 50)), 1),
                            'p95': round(float(np.percentile(values, 95)), 1)}
    result = {'mode': args.mode, 'samples': samples, 'summary': summary}
    print(json.dumps(summary, indent=2), flush=True)
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return int(not all(row['passed'] for row in samples))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8001')
    parser.add_argument('--runs', type=int, default=3, help='Measured turns in each language')
    parser.add_argument('--warmup', type=int, default=1, help='Additional turns per language excluded from percentiles')
    parser.add_argument('--mode', choices=('ptt', 'handsfree'), default='ptt')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--model', help='Override the seeded agent with an installed local chat model')
    parser.add_argument('--keep-conversations', action='store_true', help='Keep benchmark calls in the local dashboard')
    args = parser.parse_args()
    if args.runs < 1 or args.warmup < 0:
        parser.error('runs must be positive and warmup must be nonnegative')
    raise SystemExit(asyncio.run(run(args)))


if __name__ == '__main__':
    main()
