"""Compare local Faster-Whisper profiles on frozen synthetic speech."""

import argparse
import asyncio
import base64
import hashlib
import json
import re
import time
import unicodedata
from pathlib import Path

import psutil

from backend.app.audio.speech import SpeechError, SpeechService
from backend.app.audio.vad import RATE
from backend.app.core.config import ROOT, Settings
from backend.app.core.performance import percentiles

from .benchmark_voice import pcm16

CASES = ROOT / "benchmarks" / "voice_cases.json"


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(str.maketrans("أإآٱىـ", "ااااي "))
    chars = [str(unicodedata.decimal(char)) if char.isdecimal() else char
             for char in text if not unicodedata.combining(char)]
    return " ".join(re.findall(r"[^\W_]+", "".join(chars), flags=re.UNICODE))


def distance(reference, observed):
    previous = list(range(len(observed) + 1))
    for row, expected in enumerate(reference, 1):
        current = [row]
        for col, actual in enumerate(observed, 1):
            current.append(min(current[-1] + 1, previous[col] + 1, previous[col - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def score(reference, observed, entities):
    ref, guess = normalize(reference), normalize(observed)
    observation = f" {guess} "
    return {
        "word_errors": distance(ref.split(), guess.split()), "words": len(ref.split()),
        "character_errors": distance(ref.replace(" ", ""), guess.replace(" ", "")),
        "characters": len(ref.replace(" ", "")),
        "entities_found": sum(any(f" {normalize(value)} " in observation for value in aliases) for aliases in entities),
        "entities": len(entities),
    }


async def fixtures(path, settings):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    service = SpeechService(settings)
    audio = {}
    for case in cases:
        parts = [pcm16(await service.synthesize(text, language))
                 for language, text in case.get("segments", [[case["language"], case["text"]]])]
        audio[case["id"]] = base64.b64encode(bytes(RATE // 8 * 2).join(parts)).decode("ascii")
    frozen = {"kind": "synthetic-piper", "rate": RATE, "cases": cases, "audio": audio,
              "voices": {"en": settings.voice_en, "ar": settings.voice_ar}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(frozen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return frozen


def aggregate(rows):
    valid = [row for row in rows if "ms" in row and not row["warmup"]]
    group = [row for row in rows if not row["warmup"]]
    return {
        "n": len(group), "errors": sum("error" in row for row in group),
        "wer": sum(row["word_errors"] for row in group) / max(1, sum(row["words"] for row in group)),
        "cer": sum(row["character_errors"] for row in group) / max(1, sum(row["characters"] for row in group)),
        "entity_recall": sum(row["entities_found"] for row in group) / max(1, sum(row["entities"] for row in group)),
        "latency_ms": percentiles([row["ms"] for row in valid]) if valid else None,
        "rtf": percentiles([row["rtf"] for row in valid]) if valid else None,
        "cpu_ms": percentiles([row["cpu_ms"] for row in valid]) if valid else None,
    }


async def run(args):
    settings = Settings(whisper_model=args.model, whisper_beam_size=args.beam, whisper_threads=args.threads)
    frozen = await fixtures(args.fixtures, settings)
    service = SpeechService(settings)
    process = psutil.Process()
    samples = []
    for repeat in range(args.repeats + 1):
        for case in frozen["cases"]:
            if repeat == 0 and case["id"] != frozen["cases"][0]["id"]:
                continue
            pcm = base64.b64decode(frozen["audio"][case["id"]], validate=True)
            at = time.perf_counter()
            cpu_at = time.process_time()
            row = {"id": case["id"], "dialect": case["dialect"], "language": case["language"],
                   "warmup": repeat == 0, "seconds": len(pcm) / (2 * RATE)}
            try:
                result = await service.transcribe(pcm, "auto")
                elapsed = (time.perf_counter() - at) * 1000
                row.update(transcript=result.text, detected=result.language, ms=round(elapsed, 2),
                           rtf=round(elapsed / (row["seconds"] * 1000), 3),
                           cpu_ms=round((time.process_time() - cpu_at) * 1000, 2),
                           load_ms=result.model_load_ms, rss_mib=round(process.memory_info().rss / 2**20))
            except SpeechError as exc:
                row.update(transcript="", error=str(exc))
            row.update(score(case["text"], row["transcript"], case["entities"]))
            samples.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    result = {"model": args.model, "beam": args.beam, "threads": args.threads,
              "compute_type": settings.whisper_compute_type, "device": settings.whisper_device,
              "fixtures_sha256": hashlib.sha256(args.fixtures.read_bytes()).hexdigest(),
              "summary": aggregate(samples), "samples": samples,
              "languages": {lang: aggregate([s for s in samples if s["language"] == lang]) for lang in ("ar", "en")},
              "dialects": {dialect: aggregate([s for s in samples if s["dialect"] == dialect])
                           for dialect in dict.fromkeys(case["dialect"] for case in frozen["cases"])}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", choices=("small", "base"), default="small")
    parser.add_argument("--beam", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--threads", type=int, choices=range(1, 17), default=4)
    parser.add_argument("--repeats", type=int, choices=range(1, 6), default=1)
    asyncio.run(run(parser.parse_args()))
