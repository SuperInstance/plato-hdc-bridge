#!/usr/bin/env python3
"""
bake_room.py — Bake a PLATO room to SRAM from the command line.

Usage:
  python3 scripts/bake_room.py deadband_protocol
  python3 scripts/bake_room.py fleet_lessons --output /var/tmp/sram/
  python3 scripts/bake_room.py --judge "AVX-512 constraint" deadband_protocol
"""
import sys
import json
from pathlib import Path

# Add parent dir to path so we can import plato_hdc_bridge
sys.path.insert(0, str(Path(__file__).parent.parent))

from plato_hdc_bridge import bake_room, bake_and_judge


def main():
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        sys.exit(0)

    # Parse flags
    do_judge = False
    output_dir = "/tmp"
    room_name = None

    for i, arg in enumerate(args):
        if arg == "--judge":
            do_judge = True
            judge_text = args[i + 1] if i + 1 < len(args) and not args[i + 1].startswith("--") else None
            if not judge_text:
                print("Error: --judge requires a text argument")
                sys.exit(1)
        elif arg == "--output" and i + 1 < len(args):
            output_dir = args[i + 1]
        elif not arg.startswith("--"):
            room_name = arg

    if not room_name:
        print("Error: room name required")
        sys.exit(1)

    print(f"Baking room: {room_name}")

    if do_judge and judge_text:
        print(f"Will judge: {judge_text}")
        result = bake_and_judge(room_name, judge_text, threshold=10, output_dir=output_dir)
        print("\n=== Baked ===")
        print(json.dumps(result["baked"], indent=2))
        print("\n=== Judgment ===")
        print(json.dumps(result["judgment"], indent=2))
    else:
        result = bake_room(room_name, output_dir)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()