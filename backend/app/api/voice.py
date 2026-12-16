"""WebSocket transport for utterance-based local voice conversations."""

import asyncio
import base64
import contextlib
import io
import logging
import re
import time
import uuid
import wave
from typing import Annotated, Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..audio.speech import SpeechError, spoken_text
from ..audio.vad import MAX_AUDIO_BYTES, RATE, VoiceDetector
from ..core.performance import CLIENT_STAGES
from ..core.privacy import mask
from ..providers.ollama import OllamaError


router = APIRouter()
logger = logging.getLogger(__name__)
MAX_FRAME_BYTES = RATE  # 500 ms, while normal worklet frames are much smaller.
MAX_CONNECTIONS = 8
ARABIC = re.compile(r'[\u0621-\u064a]')
BOUNDARY = re.compile(r'[!?؟\n]+|\.(?=\s|$)')
ClientMetric = Annotated[float, Field(ge=0, le=900_000, allow_inf_nan=False, strict=True)]


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    type: Literal['record_start', 'record_end', 'interrupt', 'text', 'configure', 'confirm', 'client_metrics']
    text: str | None = Field(None, max_length=1600)
    mode: Literal['ptt', 'handsfree'] | None = None
    muted: bool | None = None
    language: Literal['auto', 'en', 'ar'] | None = None
    voice: str | None = Field(None, max_length=100)
    speed: float | None = Field(None, ge=0.6, le=1.6)
    confirmation_id: str | None = Field(None, min_length=12, max_length=100, pattern=r'^[A-Za-z0-9_-]+$')
    turn_id: str | None = Field(None, pattern=r'^[a-f0-9]{32}$')
    metrics: dict[str, ClientMetric] | None = Field(None, max_length=12)
    partial_stt: bool | None = None


class TokenBucket:
    def __init__(self, capacity: int, per_second: int):
        self.capacity = capacity
        self.per_second = per_second
        self.balance = float(capacity)
        self.at = time.monotonic()

    def spend(self, amount: int) -> bool:
        now = time.monotonic()
        self.balance = min(self.capacity, self.balance + (now - self.at) * self.per_second)
        self.at = now
        if self.balance < amount:
            return False
        self.balance -= amount
        return True


class PhraseBuffer:
    def __init__(self):
        self.text = ''

    def push(self, delta: str) -> list[str]:
        self.text += delta
        phrases = []
        while self.text:
            boundary = BOUNDARY.search(self.text)
            if boundary and boundary.end() <= 260:
                cut = boundary.end()
            elif len(self.text) > 260:
                split = self.text.rfind(' ', 100, 261)
                cut = split if split >= 0 else 260
            else:
                break
            phrase, self.text = self.text[:cut].strip(), self.text[cut:]
            if any(character.isalnum() for character in phrase):
                phrases.append(phrase)
        return phrases

    def flush(self) -> str:
        end = self.text.strip()
        self.text = ''
        return end if any(character.isalnum() for character in end) else ''


class VoiceConnection:
    def __init__(self, ws: WebSocket, session: dict):
        self.ws = ws
        self.session_id = session['id']
        self.speech = ws.app.state.speech
        self.store = ws.app.state.store
        self.respond = ws.app.state.respond
        self.settings = ws.app.state.settings
        self.language = session.get('language') or 'auto'
        self.voice = session.get('voice') or 'auto'
        self.speed = 1.0
        self.mode = 'ptt'
        self.muted = False
        self.mute_version = 0
        self.current_id: str | None = None
        self.turn: asyncio.Task | None = None
        self.ptt: bytearray | None = None
        self.playing_until = 0.0
        self.activity = VoiceDetector(
            threshold=float(getattr(self.settings, 'vad_threshold', 0.013)),
            end_silence_ms=int(getattr(self.settings, 'vad_end_ms', 650)),
        )
        self.audio_budget = TokenBucket(160_000, 64_000)
        self.command_budget = TokenBucket(24, 8)
        self.send_lock = asyncio.Lock()
        self.capture_started_at: float | None = None
        self.processed_turns = 0
        self.turn_profile: dict | None = None
        self.turn_metrics_saved = False
        self.client_reported = False
        self.first_audio_delivered = False
        self.partial_enabled = bool(getattr(self.settings, 'partial_stt', False))
        self.partial_task: asyncio.Task | None = None
        self.partial_attempted = False

    async def send(self, event_type: str, turn_id: str | None = None, **payload) -> None:
        event = {'type': event_type, **payload}
        if turn_id is not None:
            event['turn_id'] = turn_id
        async with self.send_lock:
            await self.ws.send_json(event)

    async def state(self, state: str, turn_id: str | None = None) -> None:
        await self.send('state', turn_id, state=state)

    @property
    def resting(self) -> str:
        return 'listening' if self.mode == 'handsfree' else 'idle'

    @property
    def playing(self) -> bool:
        return time.monotonic() < self.playing_until

    async def cancel(self, *, notify: bool) -> None:
        previous = self.current_id
        was_recording = self.ptt is not None or self.activity.active
        active = (self.turn is not None and not self.turn.done()) or self.playing or was_recording
        self.current_id = None
        self.playing_until = 0.0
        self.discard_partial()
        if self.turn is not None:
            self.turn.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.turn
            self.turn = None
        if notify and previous and active:
            await self.send('interrupted', previous)

    def new_id(self) -> str:
        self.current_id = uuid.uuid4().hex
        self.capture_started_at = time.perf_counter()
        self.turn_profile = None
        self.turn_metrics_saved = self.client_reported = self.first_audio_delivered = False
        self.partial_attempted = False
        return self.current_id

    def discard_partial(self) -> None:
        if self.partial_task is not None:
            self.partial_task.cancel()
            self.partial_task = None

    def maybe_partial(self, buffer: bytearray) -> None:
        turn_id = self.current_id
        if not self.partial_enabled or not turn_id or self.partial_attempted or len(buffer) < RATE * 2 * 3:
            return
        self.partial_attempted = True
        draft = bytes(buffer[:RATE * 2 * 3])

        async def transcribe():
            try:
                result = await self.speech.partial_transcribe(draft, self.language)
                if result and self.current_id == turn_id and (self.ptt is not None or self.activity.active):
                    await self.send('partial_transcript', turn_id, text=mask(result.text), language=result.language)
            except (SpeechError, WebSocketDisconnect, OSError):
                pass

        self.partial_task = asyncio.create_task(transcribe())

    def launch(self, *, pcm: bytes | None = None, text: str | None = None,
               confirmation_id: str | None = None, silence_ms: float | None = None) -> None:
        turn_id = self.current_id or self.new_id()
        self.discard_partial()
        self.turn = asyncio.create_task(self.process(turn_id, pcm, text, confirmation_id, silence_ms))

    async def on_frame(self, data: bytes) -> None:
        if not data or len(data) % 2 or len(data) > MAX_FRAME_BYTES:
            await self.send('error', self.current_id, message='Invalid audio frame. Send mono 16 kHz PCM16.')
            return
        if not self.audio_budget.spend(len(data)):
            await self.ws.close(code=1008, reason='Audio rate exceeded')
            raise WebSocketDisconnect(1008)
        if self.mode == 'ptt':
            if self.ptt is None:
                return
            self.ptt.extend(data)
            if len(self.ptt) >= MAX_AUDIO_BYTES:
                payload = bytes(self.ptt[:MAX_AUDIO_BYTES])
                self.ptt = None
                self.launch(pcm=payload)
            else:
                self.maybe_partial(self.ptt)
            return
        activity = self.activity.feed(data, playback=self.playing)
        if activity.started:
            await self.cancel(notify=True)
            await self.state('recording', self.new_id())
        if activity.audio is not None:
            self.launch(pcm=activity.audio, silence_ms=activity.silence_ms)
        elif self.activity.active:
            self.maybe_partial(self.activity.captured)

    async def on_command(self, raw: str) -> None:
        if len(raw) > 8_192 or not self.command_budget.spend(1):
            await self.ws.close(code=1008, reason='Message limit exceeded')
            raise WebSocketDisconnect(1008)
        try:
            command = Command.model_validate_json(raw)
        except ValidationError:
            await self.send('error', self.current_id, message='Invalid voice command or setting.')
            return
        if command.type == 'configure':
            if command.mode and command.mode != self.mode:
                self.mode = command.mode
                self.ptt = None
                self.activity.reset()
                self.discard_partial()
                if self.turn is None or self.turn.done():
                    await self.state(self.resting)
            if command.muted is not None and self.muted != command.muted:
                self.muted = command.muted
                self.mute_version += 1
                if self.muted:
                    self.playing_until = 0.0
            if command.language is not None:
                self.language = command.language
            if command.voice is not None:
                if command.voice != 'auto' and not self.speech.has_voice(command.voice):
                    await self.send('error', message='That Piper voice is missing. Choose an installed voice.')
                else:
                    self.voice = command.voice
            if command.speed is not None:
                self.speed = command.speed
            if command.partial_stt is not None:
                self.partial_enabled = bool(command.partial_stt and getattr(self.settings, 'partial_stt', False))
                if not self.partial_enabled:
                    self.discard_partial()
        elif command.type == 'client_metrics':
            if (self.current_id and command.turn_id == self.current_id and self.first_audio_delivered
                    and self.turn_profile is not None and not self.client_reported):
                values = {key: round(value, 2) for key, value in (command.metrics or {}).items() if key in CLIENT_STAGES}
                if values:
                    self.client_reported = True
                    self.turn_profile.update(values)
                    if self.turn_metrics_saved:
                        self.store.merge_turn_metrics(self.session_id, self.current_id, values)
        elif command.type == 'interrupt':
            await self.cancel(notify=True)
            self.ptt = None
            self.activity.reset()
            await self.state(self.resting)
        elif command.type == 'record_start' and self.mode == 'ptt':
            await self.cancel(notify=True)
            self.ptt = bytearray()
            await self.state('recording', self.new_id())
        elif command.type == 'record_end' and self.ptt is not None:
            payload = bytes(self.ptt)
            self.ptt = None
            self.launch(pcm=payload)
        elif command.type in {'text', 'confirm'}:
            text = 'confirm' if command.type == 'confirm' else (command.text or '').strip()
            if not text or (command.type == 'confirm' and not command.confirmation_id):
                await self.send('error', message='Enter a message or select a current confirmation.')
                return
            await self.cancel(notify=True)
            self.ptt = None
            self.activity.reset()
            self.launch(text=text, confirmation_id=command.confirmation_id if command.type == 'confirm' else None)

    async def _speak(self, queue: asyncio.Queue, turn_id: str, started: float, metrics: dict) -> None:
        failed = False
        announced = False
        while True:
            item = await queue.get()
            if item is None:
                return
            text, language, mute_version = item
            text = spoken_text(text)
            if not any(character.isalnum() for character in text) or failed or self.muted or mute_version != self.mute_version:
                continue
            at = time.perf_counter()
            try:
                audio = await self.speech.synthesize(text, language, self.voice, self.speed)
            except SpeechError as exc:
                failed = True
                await self.send('error', turn_id, message=str(exc), code='tts_unavailable', recoverable=True)
                continue
            if self.muted or mute_version != self.mute_version or self.current_id != turn_id:
                continue
            metrics['tts_ms'] = round(metrics.get('tts_ms', 0) + (time.perf_counter() - at) * 1000, 1)
            if not announced:
                await self.state('speaking', turn_id)
                metrics['first_audio_ms'] = round((time.perf_counter() - started) * 1000, 1)
                metrics['tts_first_chunk_ms'] = round((time.perf_counter() - at) * 1000, 1)
                announced = True
            with wave.open(io.BytesIO(audio), 'rb') as wav:
                duration = wav.getnframes() / wav.getframerate()
            self.playing_until = max(time.monotonic(), self.playing_until) + duration
            self.first_audio_delivered = True
            sending = time.perf_counter()
            await self.send('audio', turn_id, audio=base64.b64encode(audio).decode('ascii'), format='audio/wav')
            metrics['audio_send_ms'] = round(metrics.get('audio_send_ms', 0) + (time.perf_counter() - sending) * 1000, 2)

    @staticmethod
    async def _enqueue(queue: asyncio.Queue, task: asyncio.Task, item) -> None:
        if task.done():
            await task
            return
        if not queue.full():
            queue.put_nowait(item)
            return
        pending = asyncio.create_task(queue.put(item))
        try:
            await asyncio.wait((task, pending), return_when=asyncio.FIRST_COMPLETED)
            if task.done():
                await task
        finally:
            if not pending.done():
                pending.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await pending

    async def process(self, turn_id: str, pcm: bytes | None, text: str | None, confirmation_id: str | None,
                      silence_ms: float | None = None) -> None:
        started = time.perf_counter()
        metrics: dict = {}
        self.turn_profile = metrics
        self.processed_turns += 1
        queue: asyncio.Queue = asyncio.Queue(maxsize=20)
        speech_task: asyncio.Task | None = None
        try:
            language = self.language
            if pcm is not None:
                metrics.update(capture_audio_ms=round(len(pcm) / (RATE * 2) * 1000, 1),
                               handsfree=int(self.mode == 'handsfree'), first_connection_turn=int(self.processed_turns == 1))
                if self.capture_started_at is not None:
                    metrics['capture_server_span_ms'] = round((started - self.capture_started_at) * 1000, 1)
                if silence_ms is not None:
                    metrics['endpoint_silence_ms'] = silence_ms
                await self.state('transcribing', turn_id)
                before_stt = time.perf_counter()
                result = await self.speech.transcribe(pcm, language)
                metrics.update(stt_ms=result.elapsed_ms, pcm_prepare_ms=result.pcm_prepare_ms,
                               stt_model_load_ms=result.model_load_ms, stt_decode_ms=result.decode_ms,
                               stt_queue_ms=round(max(0, (time.perf_counter() - before_stt) * 1000 - result.elapsed_ms), 1))
                text, language = result.text, result.language
            if text is None:
                return
            heard = (language if language != 'auto' else 'ar' if ARABIC.search(text) else 'en')
            await self.send('transcript', turn_id, text=mask(text), language=heard,
                            input='voice' if pcm is not None else 'text')
            await self.state('thinking', turn_id)
            speech_task = asyncio.create_task(self._speak(queue, turn_id, started, metrics))
            chunks = PhraseBuffer()
            had_delta = False
            async for event in self.respond(self.session_id, text, language, confirmation_id=confirmation_id):
                kind = event.get('type')
                data = {key: value for key, value in event.items() if key not in {'type', 'turn_id'}}
                if kind == 'metrics':
                    metrics.update(data.get('metrics') or {})
                    continue
                if kind == 'notice':
                    kind = 'error'
                    data['recoverable'] = True
                if kind == 'error':
                    data.setdefault('message', 'The local agent could not complete this turn.')
                if kind in {'delta', 'final', 'sources', 'tool', 'confirmation', 'error'}:
                    await self.send(kind, turn_id, **data)
                if kind == 'delta' or (kind == 'final' and not had_delta):
                    if kind == 'delta':
                        had_delta = True
                    candidate = data.get('text', '')
                    for phrase in chunks.push(candidate):
                        speech_lang = data.get('language') or ('ar' if ARABIC.search(phrase) else heard)
                        await self._enqueue(queue, speech_task, (phrase, speech_lang, self.mute_version))
            rest = chunks.flush()
            if rest:
                await self._enqueue(queue, speech_task, (rest, 'ar' if ARABIC.search(rest) else heard, self.mute_version))
            await self._enqueue(queue, speech_task, None)
            await speech_task
        except asyncio.CancelledError:
            raise
        except (SpeechError, OllamaError) as exc:
            await self.send('error', turn_id, message=str(exc), recoverable=True)
        except (WebSocketDisconnect, OSError):
            pass
        except Exception as exc:
            logger.warning('Voice turn stopped after a local %s.', type(exc).__name__)
            with contextlib.suppress(WebSocketDisconnect, OSError, RuntimeError):
                await self.send('error', turn_id, message='Local response stopped. Start another turn.', recoverable=True)
        finally:
            if speech_task:
                if not speech_task.done():
                    speech_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await speech_task
            if self.current_id == turn_id:
                if metrics:
                    metrics['turn_ms'] = round((time.perf_counter() - started) * 1000, 1)
                    if pcm is not None and 'first_audio_ms' in metrics:
                        metrics['end_to_end_ms'] = metrics['first_audio_ms']
                    if 'llm_first_token_ms' in metrics:
                        metrics['llm_ttft_ms'] = metrics['llm_first_token_ms']
                    self.store.add_metrics(self.session_id, {'turn_id': turn_id, **metrics})
                    self.turn_metrics_saved = True
                    with contextlib.suppress(WebSocketDisconnect, OSError, RuntimeError):
                        await self.send('metrics', turn_id, metrics=metrics)
                with contextlib.suppress(WebSocketDisconnect, OSError, RuntimeError):
                    await self.state(self.resting, turn_id)

    async def run(self) -> None:
        capabilities = ['client_metrics']
        if getattr(self.settings, 'partial_stt', False):
            capabilities.append('partial_transcript')
        await self.send('ready', session_id=self.session_id, sample_rate=RATE, capabilities=capabilities)
        await self.state(self.resting)
        try:
            while True:
                frame = await asyncio.wait_for(self.ws.receive(), timeout=300)
                if frame['type'] == 'websocket.disconnect':
                    break
                if frame.get('bytes') is not None:
                    await self.on_frame(frame['bytes'])
                elif frame.get('text') is not None:
                    await self.on_command(frame['text'])
        except TimeoutError:
            await self.ws.close(code=1000, reason='Idle voice connection closed')
        except WebSocketDisconnect:
            pass
        finally:
            await self.cancel(notify=False)


@router.websocket('/api/voice/{session_id}')
async def voice_socket(ws: WebSocket, session_id: str) -> None:
    origin = ws.headers.get('origin')
    settings = ws.app.state.settings
    if origin is not None and origin not in settings.allowed_origins:
        await ws.close(code=1008, reason='Origin is not allowed')
        return
    offered = ws.scope.get('subprotocols', [])
    negotiated = 'voiceops' if 'voiceops' in offered else None
    credential = next((item for item in offered if item.startswith('token.')), '')
    token = credential[6:] if negotiated else ''
    if (not token or len(token) > 120 or len(session_id) > 80):
        await ws.close(code=1008, reason='Session credential required')
        return
    session = ws.app.state.store.session(session_id, token)
    if not session or session.get('ended') is not None:
        await ws.close(code=1008, reason='Session unavailable')
        return
    owners = getattr(ws.app.state, 'voice_sessions', None)
    if owners is None:
        owners = ws.app.state.voice_sessions = set()
    if session_id in owners or len(owners) >= getattr(settings, 'max_sockets', MAX_CONNECTIONS):
        await ws.close(code=1013, reason='Voice session already connected or server busy')
        return
    owners.add(session_id)
    try:
        await ws.accept(subprotocol=negotiated)
        await VoiceConnection(ws, session).run()
    finally:
        owners.discard(session_id)
