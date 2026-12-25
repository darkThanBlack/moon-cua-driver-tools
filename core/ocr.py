import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OCR_BIN = ROOT / "tools" / "ocr"
OCR_SRC = ROOT / "tools" / "ocr.swift"


def ensure_binary(force=False):
    """tools/ocr 不入库（依赖本机 macOS / Swift 工具链），缺少或过期时用 swiftc 现编。"""
    stale = (not OCR_BIN.exists()) or (
        OCR_SRC.exists() and OCR_BIN.stat().st_mtime < OCR_SRC.stat().st_mtime
    )
    if not force and not stale:
        return OCR_BIN
    if not OCR_SRC.exists():
        raise RuntimeError(f"ocr source missing: {OCR_SRC}")
    cmd = ["xcrun", "swiftc", "-O", str(OCR_SRC), "-o", str(OCR_BIN)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not OCR_BIN.exists():
        raise RuntimeError(f"ocr build failed: {r.stderr.strip() or r.stdout.strip()}")
    return OCR_BIN


def run(png_path, crop=None):
    png = str(png_path)
    cmd = [str(ensure_binary()), png]
    if crop:
        cmd += ["--crop"] + [str(int(v)) for v in crop]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    # 旧机器拷来的二进制可能和当前 macOS 不兼容（dyld ... newer than running OS），重编一次再试
    if r.returncode != 0 and "dyld" in r.stderr:
        ensure_binary(force=True)
        t0 = time.time()
        r = subprocess.run([str(OCR_BIN), png] + (cmd[2:] if crop else []),
                           capture_output=True, text=True, timeout=30)
    total_ms = round((time.time() - t0) * 1000)
    if r.returncode != 0:
        raise RuntimeError(f"ocr failed: {r.stderr.strip()}")
    data = json.loads(r.stdout)
    data["total_ms"] = total_ms
    return data


if __name__ == "__main__":
    print(ensure_binary(force="--force" in sys.argv))
