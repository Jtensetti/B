"""Bounded opt-in behavioral checks before a Hive is published."""
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time

from .types import BError


WORKFLOW_LIMIT = 64 * 1024
_WORKFLOW_CASES_MAX = 8
_WORKFLOW_SECONDS = 10


def load_workflow(path):
    def unique_keys(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("duplicate key")
        return result

    # Escaping can make a UTF-8 test case larger on disk than its decoded bytes.
    size = 8 * _WORKFLOW_CASES_MAX * 2 * WORKFLOW_LIMIT
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) > size:
        raise BError("E_WORKFLOW_CASES", "Workflow case file is too large")
    try:
        cases = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
        if not isinstance(cases, list) or not 1 <= len(cases) <= _WORKFLOW_CASES_MAX:
            raise ValueError("expected 1 to 8 cases")
        for row in cases:
            if not isinstance(row, dict) or set(row) != {"stdin", "stdout"}:
                raise ValueError("each case needs stdin and stdout")
            for value in row.values():
                if not isinstance(value, str) or len(value.encode("utf-8")) > WORKFLOW_LIMIT:
                    raise ValueError("stdin and stdout must be UTF-8 text up to 64 KiB each")
    except ValueError as exc:
        raise BError("E_WORKFLOW_CASES", f"Invalid workflow cases: {exc}") from exc
    return cases


def _run_bounded(command, data, cwd, env):
    # This selector runner is only used on Linux. A new process group lets
    # a failed check terminate the packaged launcher's ordinary child hosts.
    cutoff = time.monotonic() + _WORKFLOW_SECONDS
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                for pipe in (proc.stdout, proc.stderr):
                    os.set_blocking(pipe.fileno(), False)
                    selector.register(pipe, selectors.EVENT_READ)
                if data:
                    os.set_blocking(proc.stdin.fileno(), False)
                    selector.register(proc.stdin, selectors.EVENT_WRITE)
                else:
                    proc.stdin.close()
                buffers = {proc.stdout: bytearray(), proc.stderr: bytearray()}
                sent = 0
                while selector.get_map():
                    time_left = cutoff - time.monotonic()
                    if time_left <= 0:
                        raise TimeoutError("program timed out")
                    for key, event in selector.select(time_left):
                        stream = key.fileobj
                        if event == selectors.EVENT_WRITE:
                            try:
                                sent += os.write(key.fd, data[sent:sent + 4096])
                            except BrokenPipeError:
                                sent = len(data)
                            except BlockingIOError:
                                continue
                            if sent == len(data):
                                selector.unregister(stream)
                                stream.close()
                        else:
                            try:
                                chunk = os.read(key.fd, 8192)
                            except BlockingIOError:
                                continue
                            if not chunk:
                                selector.unregister(stream)
                                stream.close()
                            else:
                                buf = buffers[stream]
                                if len(buf) + len(chunk) > WORKFLOW_LIMIT:
                                    raise ValueError("program exceeded the output limit")
                                buf.extend(chunk)
                remaining = max(0, cutoff - time.monotonic())
                code = proc.wait(timeout=remaining)
                return code, bytes(buffers[proc.stdout]), bytes(buffers[proc.stderr])
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise


def verify_archive(engine, archive, cases, work):
    with archive.open('rb') as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    for i, row in enumerate(cases, 1):
        cwd = Path(work) / f"case-{i}"
        cwd.mkdir()
        env = {"PATH": "", "HOME": str(cwd), "BPACK_CACHE": str(Path(work) / "cache")}
        reason = None
        try:
            code, out, err = _run_bounded([engine, "run", "--expect-sha256", digest, archive],
                                          row["stdin"].encode("utf-8"), cwd, env)
        except (TimeoutError, subprocess.TimeoutExpired):
            reason = "program timed out"
        except ValueError as exc:
            reason = str(exc)
        except OSError:
            reason = "program could not be run"
        else:
            if code != 0:
                reason = "program did not exit successfully"
            elif err:
                reason = "program wrote to stderr"
            elif out != row["stdout"].encode("utf-8"):
                reason = "stdout did not match"
        if reason:
            raise BError("E_WORKFLOW_BEHAVIOR", f"case {i}: {reason}")
    # The runner reads a private, receipt-pinned copy. Do not publish the
    # staged path if anything changed its bytes while the cases were running.
    with archive.open('rb') as stream:
        after = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != after:
        raise BError("E_WORKFLOW_BEHAVIOR", "sealing candidate changed during the workflow check")
    canonical = json.dumps(cases, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "format": "bee-hive-workflow-v1",
        "hive_sha256": digest,
        "cases_sha256": hashlib.sha256(canonical).hexdigest(),
        "case_count": len(cases),
    }
