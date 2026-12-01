"""Call a separately checked BIR provider over the standalone engine protocol."""
from contextlib import contextmanager
import json
import subprocess


@contextmanager
def library_calls(engine, facade):
    with subprocess.Popen([engine, "serve", str(facade)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as server:
        def remote(name, *args):
            server.stdin.write(json.dumps({"name": name, "args": args}, allow_nan=False) + "\n")
            server.stdin.flush()
            line = server.stdout.readline()
            if not line:
                raise RuntimeError(f"E_LIBRARY: B engine stopped during {name}")
            response = json.loads(line)
            if "error" in response:
                raise RuntimeError(response["error"])
            return response["value"]
        try:
            yield remote
        finally:
            server.stdin.close()
