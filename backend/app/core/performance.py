"""Numeric summaries and resource snapshots for the local console."""

import asyncio
import csv
import math
import shutil
import subprocess
import time
from collections import defaultdict

import psutil

CLIENT_STAGES = frozenset({
    "browser_capture_ms", "browser_frame_delivery_ms", "browser_endpoint_ack_ms",
    "browser_first_audio_receive_ms", "browser_wav_decode_ms", "browser_playback_scheduled_ms",
    "browser_playback_startup_ms", "browser_first_playback_ms", "browser_output_estimate_ms",
    "browser_resample_ms",
})
TURN_STAGES = CLIENT_STAGES | frozenset({
    "capture_server_span_ms", "capture_audio_ms", "endpoint_silence_ms", "pcm_prepare_ms", "stt_model_load_ms",
    "stt_decode_ms", "stt_queue_ms", "stt_ms", "rag_ms", "embedding_model_load_ms",
    "embedding_inference_ms", "llm_first_token_ms", "llm_model_load_ms", "llm_prompt_eval_ms",
    "llm_tokens_per_second", "llm_tool_ms", "tts_ms", "tts_first_chunk_ms", "audio_send_ms",
    "first_audio_ms", "end_to_end_ms", "turn_ms",
})


def percentiles(values):
    ordered = sorted(values)

    def percentile(fraction):
        index = (len(ordered) - 1) * fraction
        lower = math.floor(index)
        upper = math.ceil(index)
        return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower), 2)

    return {"n": len(ordered), "p50": percentile(0.5), "p95": percentile(0.95)}


def summarize_turns(turns):
    stage_values = defaultdict(list)
    by_mode = defaultdict(list)
    turn_count = 0
    for turn in turns:
        if "stt_ms" not in turn:
            continue
        turn_count += 1
        for key in TURN_STAGES & turn.keys():
            value = turn[key]
            if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                stage_values[key].append(value)
        if isinstance(turn.get("end_to_end_ms"), (int, float)) and "handsfree" in turn:
            by_mode["handsfree" if turn["handsfree"] else "ptt"].append(turn["end_to_end_ms"])
    return {"stages": {name: percentiles(values) for name, values in sorted(stage_values.items())},
            "turn_count": turn_count, "by_mode": {mode: percentiles(values) for mode, values in by_mode.items()}}


class RuntimeSampler:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._captured_at = 0.0
        self._previous_cpu = psutil.cpu_times()
        self._process = psutil.Process()
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._snapshot = {}

    def _gpu(self):
        if not self._nvidia_smi:
            return None
        try:
            result = subprocess.run(
                [self._nvidia_smi, "--query-gpu=name,utilization.gpu,memory.used,memory.total,driver_version",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            rows = [row for row in csv.reader(result.stdout.splitlines(), skipinitialspace=True) if len(row) == 5]
            name, utilization, used, total, driver = max(rows, key=lambda row: int(row[3]))
            return {"name": name, "utilization_percent": int(utilization) if utilization.isdigit() else None,
                    "vram_used_mib": int(used) if used.isdigit() else None, "vram_total_mib": int(total), "driver": driver}
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def _sample(self):
        current = psutil.cpu_times()
        elapsed = sum(current) - sum(self._previous_cpu)
        idle = current.idle - self._previous_cpu.idle
        self._previous_cpu = current
        memory = psutil.virtual_memory()
        return {"cpu_percent": round(max(0.0, min(100.0, 100 * (1 - idle / elapsed))), 1) if elapsed > 0 else None,
                "ram_used_mib": round((memory.total - memory.available) / 2**20),
                "ram_total_mib": round(memory.total / 2**20),
                "api_rss_mib": round(self._process.memory_info().rss / 2**20),
                "gpu": self._gpu()}

    async def snapshot(self):
        async with self._lock:
            if time.monotonic() - self._captured_at >= 5:
                self._snapshot = await asyncio.to_thread(self._sample)
                self._captured_at = time.monotonic()
            return dict(self._snapshot)
