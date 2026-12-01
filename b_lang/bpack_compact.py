"""Compact form: 2-byte magic B2, little-endian CRC-32 of the compressed payload, one complete RFC 1951 stream.

Readers also accept BPB1 (magic, SHA-256 of the payload, stream)."""
import hashlib
import struct
import zlib

from . import native

MAX_BIR_BYTES = 128 << 20


def publish(raw, output, edition):
    compressor = zlib.compressobj(level=6, wbits=-15)
    payload = compressor.compress(raw) + compressor.flush()
    native.publish(b"B2" + struct.pack("<I", zlib.crc32(payload)) + payload, output)
    file = {"path": "program.bir", "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw), "executable": False}
    return {"format": "bpack", "version": 1, "edition": edition, "external_requirements": [],
            "targets": [{"os": "any", "arch": "any", "entry": "@bir", "args": ["program.bir"], "files": [file]}]}
