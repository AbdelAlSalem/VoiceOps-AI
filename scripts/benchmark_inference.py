"""Compare installed Ollama models on isolated loopback Ollama processes."""

import argparse
import itertools
import json
import math
import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

MODEL = "qwen3:4b-instruct"
EMBEDDING_MODEL = "bge-m3"
FEE = "The first dental consultation costs 150 SAR. Cite the supporting source as [1]."
TOOLS = [{"type": "function", "function": {"name": "get_available_appointments",
    "description": "List appointment options without changing any bookings.",
    "parameters": {"type": "object", "properties": {"department": {"type": "string", "enum": ["dental"]}},
                   "required": ["department"]}}}]
CASES = [
    ("en-fee", "How much is the first dental consultation?", False),
    ("ar-fee", "كم تبلغ تكلفة استشارة الأسنان الأولى؟", False),
    ("en-tool", "Check the dental clinic's appointment availability.", True),
    ("ar-tool", "تحقق من المواعيد المتاحة في قسم الأسنان.", True),
]


def diagnostics():
    result = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu",
                             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
    memory, usage = result.stdout.splitlines()[0].split(",")
    return {"vram_used_mib": int(memory), "gpu_utilization_pct": int(usage)}


def chat(client, case, profile, threads):
    name, prompt, use_tools = case
    options = {"num_ctx": 4096, "num_predict": 96, "temperature": 0}
    if profile == "cpu":
        options["num_gpu"] = 0
    if threads:
        options["num_thread"] = threads
    system = ("Reply briefly and use get_available_appointments when asked to check availability. "
              "Answer in the user's language.") if use_tools else (
        "Use only the supplied source. Answer in the user's language in one short sentence.\n[1] " + FEE)
    request = {"model": MODEL, "stream": True, "think": False, "keep_alive": "10m", "options": options,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if use_tools:
        request["tools"] = TOOLS
    started = time.perf_counter()
    first = None
    parts, calls = [], []
    final = {}
    with client.stream("POST", "/api/chat", json=request) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line:
                continue
            row = json.loads(line)
            if row.get("error"):
                raise RuntimeError("Ollama's local runner stopped before the response finished.")
            message = row.get("message", {})
            if message.get("content") or message.get("tool_calls"):
                first = first or time.perf_counter()
            parts.append(message.get("content", ""))
            calls.extend(message.get("tool_calls", []))
            if row.get("done"):
                final = row
    if not final:
        raise RuntimeError("Incomplete chat stream.")
    answer = "".join(parts)
    matches = any(call.get("function", {}).get("name") == "get_available_appointments"
                  and call["function"].get("arguments") == {"department": "dental"} for call in calls)
    amount = answer.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    valid = matches if use_tools else "150" in amount and "[1]" in amount
    return {"case": name, "ttft_ms": round((first - started) * 1000, 1) if first else None,
            "total_ms": round((time.perf_counter() - started) * 1000, 1),
            "load_ms": round(final.get("load_duration", 0) / 1e6, 1),
            "prompt_ms": round(final.get("prompt_eval_duration", 0) / 1e6, 1),
            "prompt_tokens": final.get("prompt_eval_count"),
            "tokens_per_sec": round(final.get("eval_count", 0) * 1e9 / final["eval_duration"], 1)
                if final.get("eval_duration") else None, "passed": valid}


def percentile(values, p):
    values = sorted(values)
    if not values:
        return None
    position = (len(values) - 1) * p
    low, high = math.floor(position), math.ceil(position)
    return round(values[low] + (values[high] - values[low]) * (position - low), 1)


def run(profile, count, threads):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    env = {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{port}", "OLLAMA_NO_CLOUD": "1",
           "OLLAMA_NOPRUNE": "1", "OLLAMA_NUM_PARALLEL": "1", "CUDA_VISIBLE_DEVICES": "-1",
           "OLLAMA_VULKAN": "0" if profile == "cpu" else "1", "OLLAMA_MAX_LOADED_MODELS": "2"}
    if profile == "cpu":
        env["GGML_VK_VISIBLE_DEVICES"] = "-1"
    first = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="voiceops-ollama-") as folder:
        logfile = Path(folder) / "ollama.log"
        with logfile.open("w", encoding="utf-8") as log, httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=100, trust_env=False
        ) as client:
            process = subprocess.Popen(["ollama", "serve"], env=env, stdout=log, stderr=log,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for _ in range(80):
                    if process.poll() is not None:
                        raise RuntimeError("The isolated Ollama server did not start.")
                    try:
                        version = client.get("/api/version", timeout=1).raise_for_status().json()["version"]
                        break
                    except httpx.HTTPError:
                        time.sleep(.25)
                else:
                    raise RuntimeError("The isolated Ollama server did not become ready.")
                startup_ms = round((time.perf_counter() - first) * 1000, 1)
                cold = chat(client, CASES[0], profile, threads)
                print(profile, "cold", json.dumps(cold), flush=True)
                cold_embedding = client.post("/api/embed", json={"model": EMBEDDING_MODEL, "input": "Cedar Clinic",
                    "keep_alive": "10m", "options": {"num_gpu": 0}}).raise_for_status().json()
                measured = []
                for case in itertools.islice(itertools.cycle(CASES), count):
                    sample = chat(client, case, profile, threads)
                    measured.append(sample)
                    print(profile, "warm", json.dumps(sample), flush=True)
                residency = client.get("/api/ps").raise_for_status().json()["models"]
                if profile == "vulkan":
                    model = next((item for item in residency if item["name"] == MODEL), {})
                    if not model.get("size_vram"):
                        raise RuntimeError("The isolated Vulkan runner did not place Qwen in VRAM.")
                try:
                    system = diagnostics()
                except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                    system = {}
            finally:
                if process.poll() is None:
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=10)
                    process.wait(timeout=10)
        diagnostics_lines = [line.strip() for line in logfile.read_text(encoding="utf-8", errors="replace").splitlines()
                             if ('msg="inference compute"' in line or "offloaded " in line or "kernel image" in line)]
    return {"profile": profile, "version": version, "startup_ms": startup_ms, "cold": cold,
            "cold_embedding_load_ms": round(cold_embedding.get("load_duration", 0) / 1e6, 1),
            "warm": measured, "passed": sum(row["passed"] for row in measured),
            "warm_p50_ttft_ms": percentile([row["ttft_ms"] for row in measured if row["ttft_ms"]], .50),
            "warm_p95_ttft_ms": percentile([row["ttft_ms"] for row in measured if row["ttft_ms"]], .95),
            "warm_p50_total_ms": percentile([row["total_ms"] for row in measured], .50),
            "warm_p95_total_ms": percentile([row["total_ms"] for row in measured], .95),
            "process_gpu_snapshot": system,
            "residency": [{key: row[key] for key in ("name", "size", "size_vram", "context_length", "details") if key in row}
                          for row in residency], "runner_diagnostics": diagnostics_lines}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=("cpu", "vulkan", "both"), default="both")
    parser.add_argument("--runs", type=int, default=8, help="Warm requests in each profile, excluding cold requests.")
    parser.add_argument("--threads", type=int, default=0, help="0 uses Ollama's CPU thread choice.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Use at least one warm request.")
    results = []
    profiles = ("cpu", "vulkan") if args.profile == "both" else (args.profile,)
    for profile in profiles:
        try:
            results.append(run(profile, args.runs, args.threads))
        except (httpx.HTTPError, OSError, RuntimeError) as exc:
            results.append({"profile": profile, "error": str(exc)})
            print(profile, "failed", str(exc), flush=True)
    report = json.dumps(results, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8")
    else:
        print(report)
    return int(any(result.get("passed") != args.runs or not result.get("cold", {}).get("passed") for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
