"""
bake.py — Bake a PLATO room into an SRAM image.

Fetches all tiles from a PLATO room, generates MurmurHash3 fingerprints,
and writes a 64-byte aligned binary SRAM image suitable for XOR-POPCNT matching.
"""
import json
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
import requests

PLATO_HOST = "http://127.0.0.1:8847"
HDC_CRATE = "/home/ubuntu/.openclaw/workspace/repos/superinstance-hdc-core"
SRAM_TEMPLATE = "/tmp/plato-{room}.sram"
BLOOM_TEMPLATE = "/tmp/plato-{room}.bloom"


def get_tiles(room_name: str) -> list[dict]:
    """Fetch all tiles from a PLATO room."""
    url = f"{PLATO_HOST}/room/{room_name}"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    data = resp.json()
    tiles = data.get("tiles", [])
    if isinstance(tiles, dict):
        tiles = list(tiles.values())
    return tiles


def fingerprint_tile(tile: dict) -> int:
    """Generate a 64-bit fingerprint for a tile using the HDC crate's bake binary."""
    # Use the Rust bake binary for consistent MurmurHash3 fingerprints
    text = tile.get("question", "") or tile.get("answer", "") or str(tile)
    try:
        result = subprocess.run(
            ["cargo", "run", "--bin", "bake", "--", "--text", text],
            cwd=HDC_CRATE,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return int(result.stdout.strip(), 16)
    except Exception:
        pass
    # Fallback: simple hash if Rust binary not available
    import hashlib
    h = hashlib.sha256(text.encode()).digest()
    return struct.unpack(">Q", h[:8])[0]


def build_sram_image(tiles: list[dict]) -> bytes:
    """
    Build a binary SRAM image from tiles.
    Format: [canary 8 bytes][record 64 bytes each]...
    Each record: [fingerprint 8][lesson_id 4][flags 2][reserved 2][padding 48]
    Total: 64 bytes per record.
    """
    # Canary: hash of all fingerprints combined
    all_fp = sum(fp for fp in (fingerprint_tile(t) for t in tiles), 0)
    header = struct.pack(">Q", all_fp & 0xFFFFFFFFFFFFFFFF)

    records = []
    for lesson_id, tile in enumerate(tiles):
        fp = fingerprint_tile(tile)
        record = struct.pack(">Q", fp)                           # 8 bytes: fingerprint
        record += struct.pack("<I", lesson_id)                   # 4 bytes: lesson_id
        record += struct.pack("<H", 0)                           # 2 bytes: flags
        record += struct.pack("<H", 0)                           # 2 bytes: reserved
        record += b"\x00" * 48                                   # 48 bytes: padding to 64
        assert len(record) == 64, f"Record is {len(record)} bytes, expected 64"
        records.append(record)

    return header + b"".join(records)


def bake_room(
    room_name: str,
    output_dir: str = "/tmp",
    plato_url: Optional[str] = None,
) -> dict:
    """
    Bake a PLATO room into an SRAM image file.

    Returns: {"sram_path": str, "tile_count": int, "canary": hex}
    """
    if plato_url:
        global PLATO_HOST
        PLATO_HOST = plato_url

    tiles = get_tiles(room_name)
    if not tiles:
        raise ValueError(f"No tiles found in room '{room_name}'")

    sram_data = build_sram_image(tiles)
    sram_path = Path(output_dir) / f"plato-{room_name}.sram"
    sram_path.write_bytes(sram_data)

    canary = struct.unpack(">Q", sram_data[:8])[0]
    return {
        "sram_path": str(sram_path),
        "tile_count": len(tiles),
        "canary": hex(canary),
    }


def bake_and_judge(
    room_name: str,
    input_text: str,
    threshold: int = 10,
    output_dir: str = "/tmp",
) -> dict:
    """
    Bake a room and immediately judge an input against it.

    Returns: {"baked": {...}, "judgment": {...}}
    """
    baked = bake_room(room_name, output_dir)
    from .judge import judge_from_sram

    judgment = judge_from_sram(input_text, sram_path=baked["sram_path"], threshold=threshold)
    return {"baked": baked, "judgment": judgment}


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("Usage: python -m plato_hdc_bridge.bake <room_name> [--output /tmp]")
        sys.exit(1)

    room = sys.argv[1]
    output_dir = "/tmp"
    if "--output" in sys.argv:
        idx = sys.argv.index("--output")
        output_dir = sys.argv[idx + 1]

    result = bake_room(room, output_dir)
    print(json.dumps(result, indent=2))