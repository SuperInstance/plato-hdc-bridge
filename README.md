# PlatoHDCBridge — PLATO room → SRAM image baker

Bakes PLATO room tiles into HDC SRAM images for sub-nanosecond XOR-POPCNT matching.

## Quick Start

```bash
# Bake a room
python3 -m plato_hdc_bridge bake deadband_protocol

# Judge an input against baked SRAM
python3 -m plato_hdc_bridge judge "AVX-512 constraint checking"

# Bake + judge in one pipeline
python3 -m plato_hdc_bridge bake-and-judge fleet_lessons "your question here"
```

## Architecture

```
PLATO Room (tiles)
    ↓
fetch_tiles() — GET /room/{name}
    ↓
fingerprint_tiles() — MurmurHash3 → 64-bit fingerprints
    ↓
write_sram_image() — 64-byte aligned binary → /tmp/plato-{room}.sram
    ↓
XOR-POPCNT judge — 1 cycle per comparison
    ↓
MATCH / NOMATCH + lesson_id + Hamming distance
```

## API

```python
from plato_hdc_bridge import bake, judge

# Bake a room to SRAM
sram_path = bake("deadband_protocol", output_dir="/tmp")

# Judge input against baked SRAM
result = judge("your question", sram_path=sram_path, threshold=10)
# result = {"match": true, "lesson_id": 42, "distance": 3}

# Bake and judge in one call
result = bake_and_judge("fleet_lessons", "your question", threshold=10)
```

## Dependencies

- `requests` — for PLATO API calls
- `superinstance-hdc-core` Rust crate — for bake/judge binaries
- `subprocess` — for calling Rust binaries

## Install

```bash
pip install plato-hdc-bridge
# or
python3 -m pip install .
```