"""Reset an empty cache and checkpoint evidence outside the measured process."""

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time


EVENTS = []


def sharing_violation(error):
    return getattr(error, "winerror", None) in (5, 32, 33, 145)


def setup_operation(operation, perform):
    # This function only wraps filesystem operations. It never starts a client.
    deadline = time.monotonic() + 5.0
    while True:
        try:
            return perform()
        except OSError as error:
            if not sharing_violation(error):
                raise
            event = {"operation": operation, "error": str(error)}
            EVENTS.append(event)
            print("setup", json.dumps(event), file=sys.stderr, flush=True)
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def reset(cache):
    if not os.path.lexists(cache):
        return
    retired = Path(tempfile.mkdtemp(prefix="retired-cache-", dir=cache.parent))
    setup_operation("retire cache", lambda: cache.rename(retired / "previous"))
    if os.path.lexists(cache):
        raise RuntimeError(f"cold cache still present at {cache}")
    try:
        shutil.rmtree(retired)
    except OSError as error:
        if not sharing_violation(error):
            raise
        # A scanner may still hold a file in the retired directory. Its
        # contents are unreachable from the registered launch and firewall paths.
        event = {"operation": "defer retired directory removal", "error": str(error)}
        EVENTS.append(event)
        print("setup", json.dumps(event), file=sys.stderr, flush=True)


def write(path, data):
    raw = (json.dumps(data, indent=2, allow_nan=False) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        file.write(raw)
    try:
        setup_operation("checkpoint receipt", lambda: temp.replace(path))
    finally:
        temp.unlink(missing_ok=True)
