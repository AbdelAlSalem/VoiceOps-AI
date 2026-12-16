"""Probe the Smart Turn ONNX signal on full and deliberately truncated fixture audio."""

import argparse
import base64
import json
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from faster_whisper.feature_extractor import FeatureExtractor

from backend.app.core.performance import percentiles


def run(fixtures, model):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    mel = FeatureExtractor(chunk_length=8)
    samples = []
    for case in fixtures["cases"]:
        pcm = base64.b64decode(fixtures["audio"][case["id"]], validate=True)
        full = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        for complete in (False, True):
            audio = full if complete else full[:len(full) // 2]
            started = time.perf_counter()
            audio = audio[-128000:]
            audio = np.pad(audio, (128000 - len(audio), 0))
            audio = (audio - audio.mean()) / np.sqrt(audio.var() + 1e-7)
            features = mel(audio, padding=0)[None, :, :]
            probability = float(session.run(None, {"input_features": features})[0].item())
            samples.append({"id": case["id"], "complete": complete, "probability": round(probability, 4),
                            "predicts_complete": probability > .5,
                            "ms": round((time.perf_counter() - started) * 1000, 2)})
    return {"model": model.name, "synthetic_cut_probe": True, "samples": samples,
            "latency_ms": percentiles([row["ms"] for row in samples[1:]]),
            "completed_detected": sum(row["complete"] and row["predicts_complete"] for row in samples),
            "premature_ends": sum(not row["complete"] and row["predicts_complete"] for row in samples)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(json.loads(args.fixtures.read_text(encoding="utf-8")), args.model)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print({key: value for key, value in result.items() if key != "samples"})
