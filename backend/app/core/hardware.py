import json
import os
import platform
import shutil
import subprocess
from pathlib import Path


def detect(directory: Path) -> dict:
    gpu = None
    vram = None
    cpu = platform.processor() or platform.machine()
    ram = None
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "@{ram=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1).Name} | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=6, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            values = json.loads(result.stdout)
            ram, cpu = round(values["ram"] / 2**30, 1), values["cpu"]
        except (ValueError, KeyError, OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            ram = round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30, 1)
        except (ValueError, OSError, AttributeError):
            pass
    if shutil.which("nvidia-smi"):
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=4, check=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            cards = [line.rsplit(",", 1) for line in result.stdout.strip().splitlines()]
            gpu, size = max(cards, key=lambda card: int(card[1]))
            vram = round(int(size)/1024, 1)
        except (ValueError, IndexError, OSError, subprocess.SubprocessError):
            pass
    disk = round(shutil.disk_usage(directory).free / 2**30, 1)
    model = "qwen3:8b" if (vram or 0) >= 8 and (ram or 0) >= 15 and disk >= 12 else "qwen3:4b-instruct"
    whisper = "base" if (ram is not None and ram < 8) or disk < 8 else "small"
    if ram is not None and ram < 8:
        model = "qwen3:1.7b"
    return {"cpu": cpu.strip(), "threads": os.cpu_count(), "ram_gib": ram, "disk_free_gib": disk,
            "gpu": gpu, "vram_gib": vram, "recommended": {"model": model, "whisper": whisper, "compute": "cpu/int8"}}
