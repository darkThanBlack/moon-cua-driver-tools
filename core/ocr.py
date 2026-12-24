import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OCR_BIN = ROOT / "tools" / "ocr"


def run(png_path, crop=None):
    png = str(png_path)
    cmd = [str(OCR_BIN), png]
    if crop:
        cmd += ["--crop"] + [str(int(v)) for v in crop]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    total_ms = round((time.time() - t0) * 1000)
    if r.returncode != 0:
        raise RuntimeError(f"ocr failed: {r.stderr.strip()}")
    data = json.loads(r.stdout)
    data["total_ms"] = total_ms
    return data
