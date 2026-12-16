"""Unit and transport tests using synthetic PCM and explicitly mocked providers."""

import asyncio
import base64
import io
import json
import math
import struct
import wave
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient

from backend.app.api.voice import router
from backend.app.audio.speech import SpeechError, Transcript
from backend.app.audio.vad import RATE, VoiceDetector, has_speech
from backend.app.providers.ollama import Ollama, OllamaError


SOCKET_PATH = '/api/voice/demo'
SOCKET_PROTOCOLS = ['voiceops', 'token.valid']


def frame(milliseconds=20):
    count = RATE * milliseconds // 1000
    return struct.pack(f'<{count}h', *(int(7500 * math.sin(i / 20)) for i in range(count)))


def wav_clip():
    target = io.BytesIO()
    with wave.open(target, 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(frame())
    return target.getvalue()


class Store:
    def __init__(self):
        self.metrics = []

    def session(self, sid, token):
        if sid == 'demo' and token == 'valid':
            return {'id': 'demo', 'language': 'auto', 'voice': 'auto', 'ended': None}
        return None

    def add_metrics(self, sid, payload):
        self.metrics.append((sid, payload))

    def merge_turn_metrics(self, sid, turn_id, payload):
        for session, row in self.metrics:
            if session == sid and row.get('turn_id') == turn_id:
                row.update(payload)


class Speech:
    def __init__(self, wait=False):
        self.wait = wait

    def has_voice(self, name):
        return name.startswith('en_US-')

    async def transcribe(self, pcm, language):
        if not has_speech(pcm):
            raise SpeechError('No speech')
        return Transcript('What are your hours?', 'en', 2)

    async def partial_transcribe(self, pcm, language):
        return Transcript('Draft caller@example.com', 'en', 1)

    async def synthesize(self, text, language, voice, speed):
        if self.wait:
            await asyncio.Event().wait()
        assert text.strip() == 'We open at eight.'
        return wav_clip()


async def respond(sid, text, language, confirmation_id=None):
    yield {'type': 'delta', 'text': 'We open at eight.'}
    yield {'type': 'delta', 'text': ' [1]'}
    yield {'type': 'final', 'text': 'We open at eight. [1]', 'language': 'en', 'sources': []}
    yield {'type': 'metrics', 'metrics': {'llm_first_token_ms': 8}}


def app(wait=False):
    instance = FastAPI()
    instance.include_router(router)
    instance.state.settings = SimpleNamespace(allowed_origins=('http://127.0.0.1:5173',))
    instance.state.store = Store()
    instance.state.speech = Speech(wait)
    instance.state.respond = respond
    return instance


def events_until(ws, event_type):
    events = []
    for _ in range(15):
        event = ws.receive_json()
        events.append(event)
        if event['type'] == event_type:
            return events
    raise AssertionError(f'Event {event_type} missing: {events}')


def open_recording(ws):
    assert ws.receive_json()['type'] == 'ready'
    assert ws.receive_json()['state'] == 'idle'
    ws.send_json({'type': 'record_start'})
    assert ws.receive_json()['state'] == 'recording'


def test_ptt_sends_voice_transcript_and_wav_with_one_turn_id():
    instance = app()
    with TestClient(instance) as client, client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as ws:
        assert ws.accepted_subprotocol == 'voiceops'
        open_recording(ws)
        for _ in range(18):
            ws.send_bytes(frame())
        ws.send_json({'type': 'record_end'})
        events = events_until(ws, 'metrics')
        kinds = {event['type']: event for event in events}
        assert kinds['transcript']['input'] == 'voice'
        assert kinds['transcript']['text'] == 'What are your hours?'
        assert kinds['final']['text'] == 'We open at eight. [1]'
        assert 'error' not in kinds
        assert sum(event['type'] == 'audio' for event in events) == 1
        with wave.open(io.BytesIO(base64.b64decode(kinds['audio']['audio'])), 'rb') as audio:
            assert audio.getnframes() > 0
        assert len({event['turn_id'] for event in events}) == 1
        assert kinds['metrics']['metrics']['end_to_end_ms'] >= 0
        assert instance.state.store.metrics[-1][1]['stt_ms'] == 2


def test_partial_is_masked_and_browser_timing_is_once_per_turn():
    instance = app()
    instance.state.settings.partial_stt = True
    with TestClient(instance) as client, client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as ws:
        assert 'partial_transcript' in ws.receive_json()['capabilities']
        ws.receive_json()
        ws.send_json({'type': 'record_start'})
        turn_id = ws.receive_json()['turn_id']
        for _ in range(10):
            ws.send_bytes(frame(300))
        draft = ws.receive_json()
        assert draft == {'type': 'partial_transcript', 'text': 'Draft [REDACTED]', 'language': 'en', 'turn_id': turn_id}
        assert instance.state.store.metrics == []
        ws.send_json({'type': 'record_end'})
        events_until(ws, 'metrics')
        ws.receive_json()
        ws.send_json({'type': 'client_metrics', 'turn_id': '0' * 32, 'metrics': {'browser_first_playback_ms': 99}})
        ws.send_json({'type': 'client_metrics', 'turn_id': turn_id, 'metrics': {'browser_first_playback_ms': 42, 'unused': 1}})
        ws.send_json({'type': 'client_metrics', 'turn_id': turn_id, 'metrics': {'browser_first_playback_ms': 99}})
        ws.send_json({'type': 'interrupt'})
        events_until(ws, 'state')
        row = instance.state.store.metrics[0][1]
        assert row['browser_first_playback_ms'] == 42
        assert 'unused' not in row


def test_handsfree_ends_after_silence_and_returns_to_listening():
    with TestClient(app()) as client, client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({'type': 'configure', 'mode': 'handsfree', 'muted': True})
        assert ws.receive_json()['state'] == 'listening'
        for _ in range(20):
            ws.send_bytes(frame())
        for _ in range(36):
            ws.send_bytes(bytes(640))
        events = events_until(ws, 'metrics')
        assert any(event['type'] == 'transcript' for event in events)
        assert not any(event['type'] == 'audio' for event in events)
        assert ws.receive_json()['state'] == 'listening'


def test_silence_never_runs_agent():
    with TestClient(app()) as client, client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as ws:
        open_recording(ws)
        for _ in range(20):
            ws.send_bytes(bytes(640))
        ws.send_json({'type': 'record_end'})
        events = events_until(ws, 'error')
        assert events[-1]['message'] == 'No speech'
        assert all(event['type'] != 'transcript' for event in events)


def test_interrupt_drops_pending_tts_and_new_turn_gets_fresh_id():
    with TestClient(app(wait=True)) as client, client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as ws:
        ws.receive_json()
        ws.receive_json()
        ws.send_json({'type': 'text', 'text': 'Read the hours to a@example.com.'})
        events = events_until(ws, 'final')
        old_id = events[-1]['turn_id']
        assert 'a@example.com' not in events[0]['text']
        ws.send_json({'type': 'interrupt'})
        interrupted = ws.receive_json()
        assert interrupted == {'type': 'interrupted', 'turn_id': old_id}
        assert ws.receive_json()['state'] == 'idle'
        ws.send_json({'type': 'configure', 'muted': True})
        ws.send_json({'type': 'text', 'text': 'Try again'})
        events = events_until(ws, 'metrics')
        assert set(event['turn_id'] for event in events) == {events[-1]['turn_id']}
        assert events[-1]['turn_id'] != old_id
        assert all(event['type'] != 'audio' for event in events)


def test_token_untrusted_origin_and_duplicate_socket_are_rejected():
    with TestClient(app()) as client:
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(SOCKET_PATH + '?token=valid'):
            pass
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS, headers={'Origin': 'https://untrusted.example'},
        ):
            pass
        with client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS) as first:
            first.receive_json()
            with pytest.raises(WebSocketDisconnect), client.websocket_connect(SOCKET_PATH, subprotocols=SOCKET_PROTOCOLS):
                pass


def test_vad_ignores_silence_and_keeps_audio_for_completed_utterance():
    detector = VoiceDetector(end_silence_ms=400)
    assert not any(detector.feed(bytes(640)).started for _ in range(35))
    assert sum(detector.feed(frame()).started for _ in range(15)) == 1
    endings = [event.audio for _ in range(26) if (event := detector.feed(bytes(640))).audio]
    assert len(endings) == 1 and has_speech(endings[0])


def test_ollama_provider_suppresses_thinking_and_reports_missing_model():
    async def check():
        def handler(req):
            if req.url.path == '/api/show':
                model = json.loads(req.content)['model']
                if model == 'missing':
                    return httpx.Response(404)
                return httpx.Response(200, json={'thinking': {'values': [True]} if model == 'always-thinks' else {}})
            if req.url.path == '/api/chat':
                body = json.loads(req.content)
                assert body['think'] is (body['model'] == 'always-thinks')
                assert body['options']['num_ctx'] == 4096
                if body['model'] == 'missing':
                    return httpx.Response(404)
                chunks = [
                    {'message': {'content': '<th', 'thinking': 'separate trace'}},
                    {'message': {'content': 'ink>private trace</thi'}},
                    {'message': {'content': 'nk>Hello'}}, {'done': True, 'eval_count': 12},
                ]
                return httpx.Response(200, text='\n'.join(json.dumps(chunk) for chunk in chunks))
            raise AssertionError(req.url)

        settings = SimpleNamespace(ollama_url='http://127.0.0.1:11434', llm_model='qwen3:4b',
                                   embedding_model='bge-m3', ollama_timeout=5, ollama_keep_alive='5m',
                                   context_tokens=4096)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            local = Ollama(settings, client)
            for model in ('qwen3:4b', 'always-thinks'):
                events = [event async for event in local.chat([{'role': 'user', 'content': 'Hello'}], model=model)]
                assert ''.join(e.get('message', {}).get('content', '') for e in events) == 'Hello'
                assert 'trace' not in str(events)
            for model in ('missing', 'foo:cloud'):
                with pytest.raises(OllamaError):
                    _ = [event async for event in local.chat([], model=model)]

    asyncio.run(check())


@pytest.mark.parametrize('emitted', [False, True])
def test_ollama_retries_gpu_failure_only_before_stream_output(emitted):
    async def check():
        gpu_layers = []

        def handler(request):
            if request.url.path == '/api/show':
                return httpx.Response(200, json={})
            assert request.url.path == '/api/chat'
            layers = json.loads(request.content)['options']['num_gpu']
            gpu_layers.append(layers)
            if layers == 0:
                return httpx.Response(200, text='{"done":true}')
            failure = '{"error":"CUDA error: device kernel image is invalid"}'
            if emitted:
                return httpx.Response(200, text='{"message":{"content":"Hello"}}\n' + failure)
            return httpx.Response(500, text=failure)

        settings = SimpleNamespace(ollama_url='http://127.0.0.1:11434', llm_model='qwen3:4b',
                                   embedding_model='bge-m3', ollama_timeout=5, ollama_keep_alive='5m',
                                   context_tokens=4096, ollama_gpu_layers=8)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            stream = Ollama(settings, client).chat([])
            if emitted:
                assert (await anext(stream))['message']['content'] == 'Hello'
                with pytest.raises(OllamaError, match='GPU runner failed'):
                    await anext(stream)
                assert gpu_layers == [8]
            else:
                assert [event async for event in stream] == [{'done': True, 'cpu_fallback': True}]
                assert gpu_layers == [8, 0]

    asyncio.run(check())
