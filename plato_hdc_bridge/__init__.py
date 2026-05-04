"""
PlatoHDCBridge — PLATO + HDC integration layer.

Bakes PLATO room tiles into SRAM images for hardware-speed matching.
"""
from .bake import bake_room, bake_and_judge
from .judge import judge_input, judge_from_sram

__version__ = "0.1.0"
__all__ = ["bake_room", "bake_and_judge", "judge_input", "judge_from_sram"]