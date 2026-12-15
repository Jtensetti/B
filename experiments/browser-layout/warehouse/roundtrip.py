import json
import sys

batch = json.load(sys.stdin.buffer)
sys.stdout.buffer.write(json.dumps(batch, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
