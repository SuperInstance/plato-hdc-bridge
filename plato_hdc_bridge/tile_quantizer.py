"""
Tile Quantizer: Bridge between PLATO knowledge tiles and FM geometric constraint blocks.

Usage:
    from plato_hdc_bridge.tile_quantizer import TileQuantizer
    
    quantizer = TileQuantizer()
    quantized = quantizer.quantize(tile)  # PLATO tile → constraint block
    vector = quantizer.pythagorean_snap("buoy-7 bait thick")
"""

import hashlib
import struct
from typing import Optional, Tuple


# Constants
ROOM_HASH_BITS = 12
VECTOR_BITS = 48
TOTAL_BITS = ROOM_HASH_BITS + VECTOR_BITS
EPSILON = 1e-6


class NormalizedContent:
    """Normalized content from a PLATO tile."""
    __slots__ = ['tokens', 'room', 'raw_content']
    
    def __init__(self, tokens: list, room: str, raw_content: str = ""):
        self.tokens = tokens
        self.room = room
        self.raw_content = raw_content


class ConstraintBlock:
    """A quantized constraint block (128 bytes)."""
    __slots__ = ['type', 'room_hash', 'timestamp', 'confidence', 'vector']
    
    TYPE_GEOMETRIC = 0
    TYPE_KNOWLEDGE = 1
    
    def __init__(self, type: int, room_hash: int, timestamp: int, 
                 confidence: int, vector: bytes):
        self.type = type
        self.room_hash = room_hash
        self.timestamp = timestamp
        self.confidence = confidence
        self.vector = vector  # 48 bits / 8 = 6 bytes
    
    @property
    def is_geometric(self) -> bool:
        return self.type == self.TYPE_GEOMETRIC
    
    @property
    def is_knowledge(self) -> bool:
        return self.type == self.TYPE_KNOWLEDGE
    
    def to_bytes(self) -> bytes:
        """Serialize to 128-bit (16 byte) format."""
        # Pack: type(1) + room_hash(2) + timestamp(4) + confidence(1) + reserved(2) + vector(6)
        # Header is 10 bytes, so the block is exactly 16 bytes (128 bits).
        return struct.pack('!BHIBH',
            self.type,
            self.room_hash,
            self.timestamp,
            self.confidence,
            0  # reserved
        ) + self.vector[:6]
    
    @classmethod
    def from_bytes(cls, data: bytes) -> 'ConstraintBlock':
        """Deserialize from bytes."""
        header = data[:10]
        type, room_hash, timestamp, confidence, _ = struct.unpack('!BHIBH', header)
        vector = data[10:16]
        return cls(type, room_hash, timestamp, confidence, vector)
    
    def __repr__(self):
        return f"ConstraintBlock(type={self.type}, room={self.room_hash}, conf={self.confidence})"


class TileQuantizer:
    """Bridge between PLATO knowledge tiles and FM constraint blocks."""
    
    STOP_WORDS = {
        'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
        'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
        'should', 'may', 'might', 'must', 'can', 'to', 'of', 'in', 'for',
        'on', 'with', 'at', 'by', 'from', 'as', 'into', 'through', 'during',
        'before', 'after', 'above', 'below', 'between', 'under', 'again',
        'further', 'then', 'once', 'here', 'there', 'when', 'where', 'why',
        'how', 'all', 'each', 'few', 'more', 'most', 'other', 'some', 'such',
        'no', 'nor', 'not', 'only', 'own', 'same', 'so', 'than', 'too',
        'very', 'just', 'and', 'but', 'if', 'or', 'because', 'until', 'while',
    }
    
    def __init__(self):
        self.room_cache = {}
    
    def normalize_content(self, tile: dict) -> NormalizedContent:
        """Extract canonical form from a PLATO knowledge tile."""
        content = tile.get('content', {})
        raw = content.get('raw', '') or content.get('question', '') or str(content)
        
        # Get room
        room = tile.get('domain', tile.get('room', 'unknown'))
        
        # Normalize text
        text = raw.lower().strip()
        tokens = self._tokenize(text)
        tokens = [t for t in tokens if t not in self.STOP_WORDS]
        tokens = sorted(set(tokens))
        
        return NormalizedContent(tokens=tokens, room=room, raw_content=raw)
    
    def _tokenize(self, text: str) -> list:
        """Simple whitespace tokenizer with punctuation removal."""
        import re
        # Split on whitespace
        words = text.split()
        # Remove punctuation from each word
        cleaned = [re.sub(r'[^a-z0-9]', '', w) for w in words]
        return [w for w in cleaned if w]
    
    def pythagorean_snap(self, content: str) -> bytes:
        """Convert string content to 48-bit Pythagorean encoding."""
        tokens = [t for t in self._tokenize(content.lower()) 
                  if t not in self.STOP_WORDS]
        
        # Hash tokens to 6-bit values
        bits = []
        for token in tokens[:8]:  # 8 tokens × 6 bits = 48 bits
            h = hashlib.md5(token.encode()).digest()[0]
            bits.extend(self._bits_from_byte(h, 6))
        
        # Pad to 48 bits
        while len(bits) < VECTOR_BITS:
            bits.append(0)
        
        # Encode as 6 bytes
        result = bytearray(6)
        for i in range(VECTOR_BITS):
            if bits[i]:
                byte_idx = i // 8
                bit_idx = 7 - (i % 8)
                result[byte_idx] |= (1 << bit_idx)
        
        return bytes(result)
    
    def _bits_from_byte(self, b: int, n_bits: int) -> list:
        """Extract n_bits from byte."""
        return [(b >> (7 - i)) & 1 for i in range(n_bits)]
    
    def quantize(self, tile: dict) -> ConstraintBlock:
        """Convert PLATO tile to constraint block format."""
        # Normalize content
        normalized = self.normalize_content(tile)
        
        # Get room hash (12 bits)
        room_hash = self._room_to_hash(normalized.room)
        
        # Get timestamp (32 bits)
        ts = tile.get('provenance', {}).get('timestamp', 0)
        if isinstance(ts, str):
            from datetime import datetime
            ts = int(datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp())
        timestamp = int(ts)
        
        # Get confidence (8 bits)
        conf = tile.get('confidence', 0.9)
        confidence = min(255, int(conf * 255))
        
        # Get Pythagorean48 vector
        raw_text = normalized.raw_content or str(tile.get('content', ''))
        vector = self.pythagorean_snap(raw_text)
        
        return ConstraintBlock(
            type=ConstraintBlock.TYPE_KNOWLEDGE,
            room_hash=room_hash,
            timestamp=timestamp,
            confidence=confidence,
            vector=vector
        )
    
    def _room_to_hash(self, room: str) -> int:
        """Convert room name to 12-bit hash."""
        if room in self.room_cache:
            return self.room_cache[room]
        
        h = hashlib.md5(room.encode()).digest()
        # Take first 12 bits of first byte + all 8 bits of second byte
        hash_val = ((h[0] & 0xF0) << 8) | h[1]
        
        # Store in cache (max 1024 entries)
        if len(self.room_cache) < 1024:
            self.room_cache[room] = hash_val
        
        return hash_val
    
    def hash_to_room(self, room_hash: int) -> Optional[str]:
        """Reverse lookup room from hash (approximate)."""
        for room, h in self.room_cache.items():
            if h == room_hash:
                return room
        return None


def encode_pythagorean48(bits: list) -> bytes:
    """Encode bit list to 48-bit Pythagorean vector (6 bytes)."""
    if len(bits) < VECTOR_BITS:
        bits = bits + [0] * (VECTOR_BITS - len(bits))
    elif len(bits) > VECTOR_BITS:
        bits = bits[:VECTOR_BITS]
    
    result = bytearray(6)
    for i in range(VECTOR_BITS):
        if bits[i]:
            byte_idx = i // 8
            bit_idx = 7 - (i % 8)
            result[byte_idx] |= (1 << bit_idx)
    
    return bytes(result)


def decode_pythagorean48(vector: bytes) -> list:
    """Decode 48-bit Pythagorean vector (6 bytes) to bit list."""
    bits = []
    for byte in vector[:6]:
        for i in range(8):
            bits.append((byte >> (7 - i)) & 1)
    return bits[:VECTOR_BITS]


# === CLI ===

def main():
    import json
    import sys
    
    quantizer = TileQuantizer()
    
    if len(sys.argv) > 1:
        # Read PLATO tile from file or JSON
        if sys.argv[1] == '-':
            tile = json.load(sys.stdin)
        else:
            with open(sys.argv[1]) as f:
                tile = json.load(f)
        
        block = quantizer.quantize(tile)
        print(f"Tile → ConstraintBlock:")
        print(f"  Type: {'knowledge' if block.is_knowledge else 'geometric'}")
        print(f"  Room hash: {block.room_hash}")
        print(f"  Timestamp: {block.timestamp}")
        print(f"  Confidence: {block.confidence/255:.2f}")
        print(f"  Vector: {block.vector.hex()}")
        print(f"  128-bit: {block.to_bytes().hex()}")
    else:
        # Interactive test
        test_texts = [
            "buoy-7 bait thick",
            "temperature 58 degrees",
            "wind from northeast 15 knots",
            "chum running thick at buoy 7 morning tide",
        ]
        
        print("Pythagorean48 encoding test:")
        print("-" * 50)
        for text in test_texts:
            vector = quantizer.pythagorean_snap(text)
            bits = decode_pythagorean48(vector)
            ones = sum(bits)
            print(f"\n{text}")
            print(f"  Vector: {vector.hex()}")
            print(f"  1-bits: {ones}/48")


if __name__ == "__main__":
    main()
