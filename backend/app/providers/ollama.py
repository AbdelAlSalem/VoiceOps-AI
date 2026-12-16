"""Async client for Ollama's local chat, model discovery and embedding APIs."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Sequence
from urllib.parse import urlsplit

import httpx


class OllamaError(RuntimeError):
    """A provider error with a message safe to display in the Studio."""


class _GpuRunnerError(OllamaError):
    """A recognized accelerator failure that can be retried before output."""


_GPU_FAILURE = re.compile(r'cuda error|vulkan (?:error|failed)|device kernel image|'
                          r'(?:cuda|vulkan|gpu).{0,75}out of (?:device )?memory', re.IGNORECASE)


class _VisibleContent:
    """Strip legacy thinking tags even when Ollama splits a tag across chunks."""

    _start = '<think>'
    _end = '</think>'

    def __init__(self):
        self.pending = ''
        self.hidden = False

    def feed(self, content: str) -> str:
        self.pending += content
        visible = []
        while self.pending:
            marker = self._end if self.hidden else self._start
            index = self.pending.lower().find(marker)
            if index >= 0:
                if not self.hidden:
                    visible.append(self.pending[:index])
                self.pending = self.pending[index + len(marker):]
                self.hidden = not self.hidden
                continue
            retained = next((n for n in range(len(marker) - 1, 0, -1)
                             if self.pending.lower().endswith(marker[:n])), 0)
            if not self.hidden:
                visible.append(self.pending[:len(self.pending) - retained])
            self.pending = self.pending[-retained:] if retained else ''
            break
        return ''.join(visible)


class Ollama:
    def __init__(self, settings, client: httpx.AsyncClient):
        self.url = str(settings.ollama_url).rstrip('/')
        address = urlsplit(self.url)
        if (address.scheme != 'http' or address.hostname not in {'127.0.0.1', 'localhost', '::1'}
                or address.username or address.password or address.path or address.query or address.fragment):
            raise ValueError('Ollama URL must use HTTP and a localhost address.')
        self.client = client
        self.default_model = settings.llm_model
        self.embedding_model = settings.embedding_model
        self.timeout = float(settings.ollama_timeout)
        self.keep_alive = settings.ollama_keep_alive
        self.context = int(settings.context_tokens)
        gpu_layers = getattr(settings, 'ollama_gpu_layers', None)
        self.runtime_options = {'num_gpu': gpu_layers} if gpu_layers is not None else {}
        embedding_layers = getattr(settings, 'ollama_embedding_gpu_layers', None)
        self.embedding_options = self.runtime_options if embedding_layers is None else {'num_gpu': embedding_layers}
        parallel = max(1, int(getattr(settings, 'ollama_concurrency', 2)))
        self._capacity = asyncio.Semaphore(parallel)
        self._waiting = 0
        self._max_pending = parallel + 8
        self._shown: dict[str, tuple[float, dict]] = {}

    @staticmethod
    def _local_model(model: str) -> str:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}', model) or re.search(
            r'(?:[:/-]cloud)(?:[:/-]|$)', model, re.IGNORECASE,
        ):
            raise OllamaError('Select a valid local Ollama model. Cloud tags are disabled.')
        return model

    @staticmethod
    def _error(response: httpx.Response, model: str | None = None) -> None:
        if response.status_code == 404 and model:
            raise OllamaError(f'Model {model} is missing. Install it with: ollama pull {model}')
        if response.status_code == 400 and model:
            raise OllamaError(f'Model {model} rejected the request. Check its chat, tools or embedding capability.')
        if response.is_error or response.is_redirect:
            raise OllamaError(f'Ollama returned HTTP {response.status_code}. Check the local Ollama logs.')

    @staticmethod
    def _check_gpu_error(message: str) -> None:
        if _GPU_FAILURE.search(message):
            raise _GpuRunnerError('The local Ollama GPU runner failed. Try CPU inference or check the Ollama logs.')

    async def _json(self, method: str, path: str, *, body: dict | None = None,
                    model: str | None = None, timeout: float | None = None) -> dict:
        try:
            response = await self.client.request(method, self.url + path, json=body,
                                                 timeout=timeout or self.timeout, follow_redirects=False)
            if response.is_server_error:
                self._check_gpu_error(response.text[:4096])
            self._error(response, model)
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError('Expected an object')
            return result
        except httpx.TimeoutException as exc:
            raise OllamaError('Local Ollama timed out. Try a smaller model or increase its timeout.') from exc
        except httpx.HTTPError as exc:
            raise OllamaError('Cannot reach local Ollama. Start the Ollama app or run `ollama serve`.') from exc
        except ValueError as exc:
            raise OllamaError('Local Ollama returned an invalid response.') from exc

    async def models(self) -> list[dict]:
        result = await self._json('GET', '/api/tags', timeout=3)
        local = []
        for item in result.get('models', []):
            name = item.get('name') if isinstance(item, dict) else None
            if not name or item.get('remote_model') or item.get('remote_host'):
                continue
            try:
                self._local_model(name)
            except OllamaError:
                continue
            local.append(item)
        return local

    async def show(self, model: str) -> dict:
        model = self._local_model(model)
        cached = self._shown.get(model)
        if cached and time.monotonic() - cached[0] < 300:
            return cached[1]
        result = await self._json('POST', '/api/show', body={'model': model}, model=model, timeout=5)
        if result.get('remote_model') or result.get('remote_host'):
            raise OllamaError('Cloud models are disabled. Select a downloaded local model.')
        if len(self._shown) >= 32:
            del self._shown[next(iter(self._shown))]
        self._shown[model] = (time.monotonic(), result)
        return result

    @staticmethod
    def _thinking_setting(model_info: dict) -> bool | str:
        modes = (model_info.get('thinking') or {}).get('values') or []
        if True in modes and False not in modes:
            # For a thinking-only model, Ollama separates the trace only when
            # the control uses a supported value. Unconditionally discard it.
            return True
        if 'low' in modes and False not in modes:
            return 'low'
        return False

    async def health(self) -> dict:
        try:
            models = await self.models()
        except OllamaError as exc:
            return {'available': False, 'models': [], 'message': str(exc)}
        try:
            version = (await self._json('GET', '/api/version', timeout=2)).get('version')
        except OllamaError:
            version = None
        try:
            resident = await self.resident_models()
        except OllamaError:
            resident = None
        names = [m['name'] for m in models]
        return {'available': True, 'models': models, 'version': version, 'resident_models': resident,
                'chat_ready': self.default_model in names,
                'embedding_ready': self.embedding_model in names or f'{self.embedding_model}:latest' in names}

    async def resident_models(self) -> list[dict]:
        data = await self._json('GET', '/api/ps', timeout=2)
        return [{key: item[key] for key in ('name', 'size', 'size_vram', 'context_length', 'expires_at') if key in item}
                for item in data.get('models', []) if isinstance(item, dict) and item.get('name')]

    async def _json_inference(self, path: str, body: dict, model: str) -> tuple[dict, bool]:
        try:
            return await self._json('POST', path, body=body, model=model), False
        except _GpuRunnerError:
            options = body['options']
            if options.get('num_gpu') == 0:
                raise
            cpu_body = {**body, 'options': {**options, 'num_gpu': 0}}
            return await self._json('POST', path, body=cpu_body, model=model), True

    async def embed(self, texts: Sequence[str], model: str | None = None, *, timings: dict | None = None) -> list[list[float]]:
        if not texts:
            return []
        model = self._local_model(model or self.embedding_model)
        await self.show(model)
        if self._waiting >= self._max_pending:
            raise OllamaError('Local inference is busy. Retry when an active turn completes.')
        self._waiting += 1
        try:
            async with self._capacity:
                data, used_cpu_fallback = await self._json_inference('/api/embed', {
                    'model': model, 'input': list(texts), 'keep_alive': self.keep_alive,
                    'options': self.embedding_options,
                }, model)
        finally:
            self._waiting -= 1
        embeddings = data.get('embeddings')
        if not isinstance(embeddings, list) or len(embeddings) != len(texts) or not all(embeddings):
            raise OllamaError('Ollama did not return a vector for each text.')
        if timings is not None:
            load, total = data.get('load_duration'), data.get('total_duration')
            if isinstance(load, int) and load >= 0:
                timings['embedding_model_load_ms'] = round(load / 1_000_000, 2)
                if isinstance(total, int) and total >= load:
                    timings['embedding_inference_ms'] = round((total - load) / 1_000_000, 2)
            if used_cpu_fallback:
                timings['embedding_cpu_fallback'] = 1
        return embeddings

    async def warmup(self, model: str | None = None) -> None:
        model = self._local_model(model or self.default_model)
        await self.show(model)
        await self._json_inference('/api/generate', {
            'model': model, 'stream': False, 'keep_alive': self.keep_alive,
            'options': {'num_ctx': self.context, **self.runtime_options},
        }, model)

    async def _chat_events(self, body: dict, model: str) -> AsyncIterator[dict]:
        visible = _VisibleContent()
        async with self.client.stream('POST', self.url + '/api/chat', json=body, timeout=self.timeout,
                                      follow_redirects=False) as response:
            if response.is_server_error:
                await response.aread()
                self._check_gpu_error(response.text[:4096])
            self._error(response, model)
            async for line in response.aiter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if not isinstance(event, dict) or 'error' in event:
                    if isinstance(event, dict) and isinstance(event['error'], str):
                        self._check_gpu_error(event['error'][:4096])
                    raise OllamaError('Ollama stopped generating. Check the active model and local Ollama logs.')
                message = event.get('message')
                if isinstance(message, dict):
                    message.pop('thinking', None)
                    message['content'] = visible.feed(message.get('content') or '')
                yield event
                if event.get('done'):
                    return
            raise OllamaError('Ollama closed the response before generation completed. Retry the turn.')

    async def chat(self, messages: Sequence[dict], *, model: str | None = None,
                   tools: list[dict] | None = None, temperature: float | None = None,
                   max_tokens: int | None = None, format: dict | str | None = None,
                   ) -> AsyncIterator[dict]:
        model = self._local_model(model or self.default_model)
        details = await self.show(model)
        body = {'model': model, 'messages': list(messages), 'stream': True, 'think': self._thinking_setting(details),
                'keep_alive': self.keep_alive, 'options': {**self.runtime_options,
                    'num_ctx': self.context, 'num_predict': max_tokens or 192,
                    'temperature': temperature if temperature is not None else 0.2,
                }}
        if tools:
            body['tools'] = tools
        if format is not None:
            body['format'] = format
        if self._waiting >= self._max_pending:
            raise OllamaError('Local inference is busy. Retry when an active turn completes.')
        self._waiting += 1
        try:
            async with asyncio.timeout(self.timeout), self._capacity:
                sent_events = False
                try:
                    async for event in self._chat_events(body, model):
                        sent_events = True
                        yield event
                except _GpuRunnerError:
                    if sent_events or body['options'].get('num_gpu') == 0:
                        raise
                    cpu_body = {**body, 'options': {**body['options'], 'num_gpu': 0}}
                    async for event in self._chat_events(cpu_body, model):
                        if event.get('done'):
                            event['cpu_fallback'] = True
                        yield event
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise OllamaError('Local Ollama timed out. Try a smaller model or increase its timeout.') from exc
        except httpx.HTTPError as exc:
            raise OllamaError('Cannot reach local Ollama. Start the Ollama app or run `ollama serve`.') from exc
        except ValueError as exc:
            raise OllamaError('Local Ollama returned an invalid stream.') from exc
        finally:
            self._waiting -= 1
