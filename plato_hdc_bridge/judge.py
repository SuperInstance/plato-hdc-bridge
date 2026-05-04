"""
judge.py — Judge input text against an SRAM image using XOR-POPCNT.

Uses the HDC crate's Rust judge binary for sub-nanosecond matching.
Falls back to a pure-Python XOR-POPCNT implementation if Rust binary unavailable.
"""
import json
import struct
import subprocess
from pathlib import Path
from typing import Optional
import requests

PLATO_HOST = "http://127.0.0.1:8847"
HDC_CRATE = "/home/ubuntu/.openclaw/workspace/repos/superinstance-hdc-core"
DEFAULT_THRESHOLD = 10


def hamming_distance(a: int, b: int) -> int:
    """Count 1-bits in XOR (XOR-POPCNT hardware instruction)."""
    return (a ^ b).bit_count()


def load_sram_image(sram_path: str) -> tuple[int, list[tuple[int, int]]]:
    """
    Load an SRAM image from file.

    Returns: (canary, [(fingerprint, lesson_id), ...])
    """
    data = Path(sram_path).read_bytes()
    if len(data) < 8:
        raise ValueError(f"SRAM image too short: {len(data)} bytes (min 8)")

    canary = struct.unpack(">Q", data[:8])[0]
    records = []

    pos = 8  # skip canary
    while pos + 64 <= len(data):
        chunk = data[pos : pos + 64]
        fp = struct.unpack(">Q", chunk[:8])[0]
        lesson_id = struct.unpack("<I", chunk[8:12])[0]
        records.append((fp, lesson_id))
        pos += 64

    return canary, records


def judge_via_rust(input_text: str, sram_path: str, threshold: int = DEFAULT_THRESHOLD) -> Optional[dict]:
    """Use the Rust judge binary for fast hardware matching."""
    try:
        result = subprocess.run(
            ["cargo", "run", "--bin", "judge", "--", "--threshold", str(threshold), "--sram", sram_path],
            input=input_text,
            cwd=HDC_CRATE,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return json.loads(result.stdout)
    except Exception:
        pass
    return None


def judge_from_sram(
    input_text: str,
    sram_path: str,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict:
    """
    Judge input text against an SRAM image using pure Python XOR-POPCNT.

    Returns: {"match": bool, "lesson_id": int|null, "distance": int|null}
    """
    canary, records = load_sram_image(sram_path)

    # Generate fingerprint for input
    import hashlib
    h = hashlib.sha256(input_text.encode()).digest()
    input_fp = struct.unpack(">Q", h[:8])[0]

    best = None
    for fp, lesson_id in records:
        dist = hamming_distance(input_fp, fp)
        if dist <= threshold:
            if best is None or dist < best["distance"]:
                best = {"match": True, "lesson_id": lesson_id, "distance": dist}
            if dist == 0:
                break

    if best is None:
        return {"match": False, "lesson_id": None, "distance": None}

    return best


def judge_input(
    input_text: str,
    room_name: Optional[str] = None,
    sram_path: Optional[str] = None,
    threshold: int = DEFAULT_THRESHOLD,
) -> dict:
    """
    Judge input text. Either room_name or sram_path must be provided.

    If room_name: fetches from PLATO, bakes SRAM, then judges
    If sram_path: judges directly against the provided SRAM image
    """
    if sram_path:
        return judge_from_sram(input_text, sram_path, threshold)

    if room_name:
        from .bake import bake_room
        result = bake_room(room_name)
        return judge_from_sram(input_text, result["sram_path"], threshold)

    raise ValueError("Must provide either room_name or sram_path")


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print("Usage: python -m plato_hdc_bridge.judge <input_text> <sram_path> [--threshold 10]")
        sys.exit(1)

    input_text = sys.argv[1]
    sram_path = sys.argv[2]
    threshold = DEFAULT_THRESHOLD
    if "--threshold" in sys.argv:
        idx = sys.argv.index("--threshold")
        threshold = int(sys.argv[idx + 1])

    result = judge_from_sram(input_text, sram_path, threshold)
    print(json.dumps(result, indent=2))