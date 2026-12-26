"""Tests for plato-hdc-bridge — SRAM baking, XOR-POPCNT judging and tile quantization."""
import struct

import pytest

from plato_hdc_bridge import bake_room, judge_input
from plato_hdc_bridge.bake import build_sram_image, fingerprint_tile, get_tiles
from plato_hdc_bridge.judge import hamming_distance, judge_from_sram, load_sram_image
from plato_hdc_bridge.tile_quantizer import (
    ConstraintBlock,
    TileQuantizer,
    decode_pythagorean48,
    encode_pythagorean48,
)

TILES = [
    {"question": "What is PLATO?", "answer": "A knowledge system."},
    {"question": "How fast is Rust?", "answer": "Rust is very fast."},
]


# ---- judge helpers -------------------------------------------------------


def test_hamming_distance_counts_differing_bits():
    assert hamming_distance(0b1010, 0b1010) == 0
    assert hamming_distance(0b1010, 0b0101) == 4
    assert hamming_distance(0, 0) == 0


def test_load_sram_image_rejects_short_file(tmp_path):
    path = tmp_path / "short.sram"
    path.write_bytes(b"abc")
    with pytest.raises(ValueError, match="too short"):
        load_sram_image(str(path))


def test_build_sram_image_layout():
    data = build_sram_image(TILES)
    # 8 byte canary + 64 bytes per record
    assert len(data) == 8 + 64 * len(TILES)
    canary = struct.unpack(">Q", data[:8])[0]
    assert canary == sum(fingerprint_tile(t) for t in TILES) & 0xFFFFFFFFFFFFFFFF


def test_sram_round_trip(tmp_path):
    path = tmp_path / "room.sram"
    path.write_bytes(build_sram_image(TILES))
    canary, records = load_sram_image(str(path))
    assert len(records) == 2
    assert records[0][1] == 0
    assert records[1][1] == 1


def test_judge_from_sram_finds_exact_match(tmp_path):
    path = tmp_path / "room.sram"
    path.write_bytes(build_sram_image(TILES))
    result = judge_from_sram("What is PLATO?", sram_path=str(path), threshold=10)
    assert result["match"] is True
    assert result["lesson_id"] == 0
    assert result["distance"] == 0


def test_judge_from_sram_reports_no_match(tmp_path):
    path = tmp_path / "room.sram"
    path.write_bytes(build_sram_image(TILES))
    result = judge_from_sram("completely unrelated string", sram_path=str(path), threshold=0)
    assert result["match"] is False
    assert result["lesson_id"] is None
    assert result["distance"] is None


def test_judge_input_requires_room_or_sram():
    with pytest.raises(ValueError, match="room_name or sram_path"):
        judge_input("hello")


def test_judge_input_uses_sram_path(tmp_path):
    path = tmp_path / "room.sram"
    path.write_bytes(build_sram_image(TILES))
    result = judge_input("What is PLATO?", sram_path=str(path), threshold=10)
    assert result["match"] is True


# ---- baking ---------------------------------------------------------------


def test_bake_room_writes_sram_file(tmp_path, monkeypatch):
    monkeypatch.setattr("plato_hdc_bridge.bake.get_tiles", lambda room: TILES)
    result = bake_room("test_room", output_dir=str(tmp_path))
    assert result["tile_count"] == 2
    assert result["sram_path"].endswith("plato-test_room.sram")
    assert result["canary"].startswith("0x")
    assert (tmp_path / "plato-test_room.sram").exists()


def test_bake_room_rejects_empty_room(tmp_path, monkeypatch):
    monkeypatch.setattr("plato_hdc_bridge.bake.get_tiles", lambda room: [])
    with pytest.raises(ValueError, match="No tiles found"):
        bake_room("empty_room", output_dir=str(tmp_path))


def test_get_tiles_normalizes_dict_payload(monkeypatch):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"tiles": {"a": {"question": "q1"}, "b": {"question": "q2"}}}

        def raise_for_status(self):
            return None

    monkeypatch.setattr("plato_hdc_bridge.bake.requests.get", lambda url, timeout=None: FakeResp())
    tiles = get_tiles("some_room")
    assert len(tiles) == 2


def test_fingerprint_tile_is_deterministic():
    assert fingerprint_tile(TILES[0]) == fingerprint_tile(TILES[0])


# ---- constraint blocks ----------------------------------------------------


def test_constraint_block_round_trip():
    block = ConstraintBlock(
        type=ConstraintBlock.TYPE_KNOWLEDGE,
        room_hash=1234,
        timestamp=1700000000,
        confidence=200,
        vector=b"\x01\x02\x03\x04\x05\x06",
    )
    raw = block.to_bytes()
    assert len(raw) == 16
    restored = ConstraintBlock.from_bytes(raw)
    assert restored.type == ConstraintBlock.TYPE_KNOWLEDGE
    assert restored.room_hash == 1234
    assert restored.timestamp == 1700000000
    assert restored.confidence == 200
    assert restored.vector == b"\x01\x02\x03\x04\x05\x06"


def test_constraint_block_type_flags():
    geo = ConstraintBlock(ConstraintBlock.TYPE_GEOMETRIC, 0, 0, 0, b"\x00" * 6)
    know = ConstraintBlock(ConstraintBlock.TYPE_KNOWLEDGE, 0, 0, 0, b"\x00" * 6)
    assert geo.is_geometric and not geo.is_knowledge
    assert know.is_knowledge and not know.is_geometric


# ---- tile quantizer -------------------------------------------------------


def test_normalize_content_strips_stop_words():
    q = TileQuantizer()
    normalized = q.normalize_content({"content": {"raw": "The fleet is a knowledge system"}, "domain": "room1"})
    assert "the" not in normalized.tokens
    assert "fleet" in normalized.tokens
    assert normalized.room == "room1"


def test_normalize_content_sorts_and_dedupes():
    q = TileQuantizer()
    normalized = q.normalize_content({"content": {"raw": "beta alpha beta gamma"}})
    assert normalized.tokens == ["alpha", "beta", "gamma"]


def test_normalize_content_defaults_room_to_unknown():
    q = TileQuantizer()
    assert q.normalize_content({"content": {"raw": "x"}}).room == "unknown"


def test_pythagorean_snap_is_deterministic_and_sized():
    q = TileQuantizer()
    snap = q.pythagorean_snap("buoy-7 bait thick")
    assert len(snap) == 6
    assert snap == q.pythagorean_snap("buoy-7 bait thick")


def test_pythagorean_snap_ignores_stop_words():
    q = TileQuantizer()
    assert q.pythagorean_snap("the and of") == q.pythagorean_snap("")


def test_encode_decode_pythagorean48_round_trip():
    bits = [1, 0, 1, 1] + [0] * 44
    vector = encode_pythagorean48(bits)
    assert len(vector) == 6
    assert decode_pythagorean48(vector)[:4] == bits[:4]


def test_encode_pythagorean48_pads_and_truncates():
    assert len(encode_pythagorean48([1])) == 6
    assert len(encode_pythagorean48([1] * 100)) == 6


def test_room_hash_is_stable_and_cached():
    q = TileQuantizer()
    first = q._room_to_hash("room1")
    assert q._room_to_hash("room1") == first
    assert q.hash_to_room(first) == "room1"


def test_hash_to_room_unknown_returns_none():
    q = TileQuantizer()
    assert q.hash_to_room(123456) is None


def test_quantize_produces_knowledge_block():
    q = TileQuantizer()
    block = q.quantize({
        "content": {"raw": "plato is the fleet knowledge system"},
        "domain": "room1",
        "confidence": 0.9,
        "provenance": {"timestamp": 1700000000},
    })
    assert block.is_knowledge
    assert block.confidence == int(0.9 * 255)
    assert block.timestamp == 1700000000
    assert len(block.vector) == 6


def test_quantize_accepts_iso_timestamp():
    q = TileQuantizer()
    block = q.quantize({
        "content": {"raw": "hello"},
        "domain": "room1",
        "provenance": {"timestamp": "2023-11-14T22:13:20Z"},
    })
    assert block.timestamp == 1700000000
