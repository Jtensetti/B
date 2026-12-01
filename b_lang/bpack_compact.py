"""BPB1: 4-byte magic, SHA-256 of compressed payload, one complete RFC 1951 stream."""
import hashlib
import zlib

from . import native

MAX_BIR_BYTES = 128 << 20


def publish(raw, output, edition):
    compressor = zlib.compressobj(level=6, wbits=-15)
    payload = compressor.compress(raw) + compressor.flush()
    native.publish(b"BPB1" + hashlib.sha256(payload).digest() + payload, output)
    file = {"path": "program.bir", "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw), "executable": False}
    return {"format": "bpack", "version": 1, "edition": edition, "external_requirements": [],
            "targets": [{"os": "any", "arch": "any", "entry": "@bir", "args": ["program.bir"], "files": [file]}]}
