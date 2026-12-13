"""Reconcile sales and refunds on Linux using a non-seekable JSON input.

From the repository root, with cc installed and a standalone bvm built:
python3 experiments/stream-ledger/pipe_check.py --engine ./bvm --out /tmp/journal.json
See PLAN.md for the registered scope. Use a fresh output file for every revision.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "journal.bee"
METER = HERE.parent / "bee-rust-replacement" / "meter.c"
EDITION = "0.39-preview"
CYCLE = 10_000
RSS_KIB = 32_768
ADDRESS_BYTES = 2 << 30
TIMEOUT = 300

# meter.c takes one executable. Replace this tiny launcher in the same PID
# so wait4 still observes the actual Hive engine, with no shell or Python.
HIVE_EXEC = b"""
#include <unistd.h>
int main(void) {
    execl("./bvm", "./bvm", "run", "journal.hive", (char *)0);
    return 125;
}
"""


class Case(NamedTuple):
    name: str
    target: str
    valid_rows: int
    extra: bytes = b""
    error: str = ""


CASES = (
    Case("reconcile", "native", 10_000_000),
    Case("syntax", "native", 1_000_000, b'{"kind":"sale","amount_ore":', "E_VALUE"),
    Case("type", "native", 1_000_000,
         b'{"kind":"sale","amount_ore":false,"control_ore":1,"manual":false}', "E_TYPE"),
    Case("difference", "native", 1_000_000,
         b'{"kind":"sale","amount_ore":1,"control_ore":2,"manual":false}', "E_ASSERT"),
    Case("row_limit", "native", 10_000_001, error="E_ASSERT"),
    Case("replay", "hive", 10_000_000),
)


def posting(j):
    amount = 1 + (j * 7919) % 100_000
    refund = j % 5 == 0
    row = dict(kind="refund" if refund else "sale", amount_ore=amount,
               control_ore=-amount if refund else amount, manual=j % 13 == 0)
    return json.dumps(row, separators=(",", ":")).encode("ascii")


def chunks(case, cycle):
    """Reuse a single encoded cycle. The complete array never exists on disk."""
    repeats, tail = divmod(case.valid_rows, CYCLE)
    yield b"["
    if repeats:
        yield cycle
        following = b"," + cycle
        for _ in range(repeats - 1):
            yield following
    last = b",".join(posting(j) for j in range(tail))
    if case.extra:
        last += (b"," if tail else b"") + case.extra
    yield (b"," if repeats and last else b"") + last + b"]"


def oracle(n):
    # Independent arithmetic over indices. Never parse generated rows or
    # consume the signed control values to compute the expected balance.
    whole, tail = divmod(n, CYCLE)
    gross = refunds = num_refunds = manual = 0
    for length, times in ((CYCLE, whole), (tail, 1)):
        gross += times * (length + sum(i * 7919 % 100_000 for i in range(length)))
        num_refunds += times * ((length + 4) // 5)
        refunds += times * sum(1 + i * 39595 % 100_000 for i in range((length + 4) // 5))
        manual += times * ((length + 12) // 13)
    return dict(rows=n, sale_count=n - num_refunds, sale_ore=gross - refunds,
                refund_count=num_refunds, refund_ore=refunds, manual_count=manual,
                net_ore=gross - 2 * refunds)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(engine, work):
    stage = work / "build"
    stage.mkdir()
    source = shutil.copyfile(SOURCE, stage / SOURCE.name)
    files = {"native": work / "journal", "hive": work / "journal.hive"}
    for target, path in files.items():
        subprocess.run([engine, "build", source, "--edition", EDITION, "--target", target,
                        "-o", path], check=True, capture_output=True, cwd=stage, timeout=TIMEOUT)
    meter = work / "meter"
    launcher = work / "run-hive"
    cc = ["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror"]
    subprocess.run([*cc, METER, "-o", meter], check=True, capture_output=True, timeout=TIMEOUT)
    subprocess.run([*cc, "-x", "c", "-", "-o", launcher], input=HIVE_EXEC,
                   check=True, capture_output=True, timeout=TIMEOUT)
    files["bvm"] = shutil.copy2(engine, work / "bvm")
    shutil.rmtree(stage)
    return {name: sha(path) for name, path in {**files, "meter": meter, "run-hive": launcher}.items()}


def limit_address_space():
    # Applies to meter.c and every exec in both arms. The much smaller
    # acceptance limit is checked against the child's measured resident peak.
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_BYTES, ADDRESS_BYTES))


def feed(pipe, case, cycle, row):
    digest = hashlib.sha256()
    generated = sent = 0
    broken = False
    with pipe:
        for chunk in chunks(case, cycle):
            # Finish hashing the intended input even if a failed child exits
            # early. Record separately exactly how many bytes reached the pipe.
            generated += len(chunk)
            digest.update(chunk)
            if broken:
                continue
            view = memoryview(chunk)
            while view:
                try:
                    written = pipe.write(view)
                except BrokenPipeError:
                    broken = True
                    break
                if not written:
                    raise OSError("pipe accepted no bytes")
                sent += written
                view = view[written:]
    row.update(input_sha256=digest.hexdigest(), input_bytes=generated, sent_bytes=sent, broken_pipe=broken)


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate report key")
    return result


def matches(row):
    if row["expected_error"]:
        return (row["exit"] == 1 and not row["stdout"]
                and row["stderr"].startswith(row["expected_error"] + ":"))
    if row["exit"] != 0 or row["stderr"]:
        return False
    try:
        actual = json.loads(row["stdout"], object_pairs_hook=unique_object)
    except ValueError:
        return False
    return (actual == row["expected_report"] and isinstance(actual, dict)
            and all(type(value) is int for value in actual.values()))


def observe(work, case, cycle, row):
    folder = work / case.name
    folder.mkdir()
    files = ("journal",) if case.target == "native" else ("bvm", "journal.hive")
    for filename in files:
        shutil.copy2(work / filename, folder / filename)
    program = folder / "journal" if case.target == "native" else work / "run-hive"
    metrics = work / (case.name + ".metrics")
    env = {"HOME": str(folder), "PATH": "", "BPACK_CACHE": str(folder / "cache")}
    row.update(expected_error=case.error, expected_report=None if case.error else oracle(case.valid_rows),
               timed_out=False)
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen([work / "meter", metrics, program], cwd=folder, env=env,
                              stdin=subprocess.PIPE, stdout=output, stderr=errors,
                              preexec_fn=limit_address_space, start_new_session=True, bufsize=0) as proc:
            def expire():
                row["timed_out"] = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            timer = threading.Timer(TIMEOUT, expire)
            timer.start()
            try:
                feed(proc.stdin, case, cycle, row)
                code = proc.wait()
            finally:
                timer.cancel()
                timer.join()
        output.seek(0)
        errors.seek(0)
        row.update(exit=code, stdout=output.read().decode("utf-8", "backslashreplace"),
                   stderr=errors.read().decode("utf-8", "backslashreplace"),
                   signal=-code if code < 0 else code - 128 if code > 128 else None)
    if not metrics.is_file():
        raise RuntimeError("no wait4 receipt")
    elapsed, rss = metrics.read_text(encoding="ascii").split()
    row.update(completion_ms=float(elapsed), peak_process_rss_kib=int(rss),
               rss_ok=0 < int(rss) <= RSS_KIB, result_ok=matches(row))
    row["passed"] = (row["result_ok"] and row["rss_ok"] and not row["broken_pipe"]
                     and not row["timed_out"] and row["signal"] is None
                     and row["input_bytes"] == row["sent_bytes"])


def run(engine, output):
    report = dict(passed=False, edition=EDITION, platform=platform.platform(), rss_limit_kib=RSS_KIB,
                  address_limit_bytes=ADDRESS_BYTES, timeout_seconds=TIMEOUT,
                  rss_source="Linux wait4 ru_maxrss after meter exec and fork", attempts=[])

    def save():
        output.seek(0)
        json.dump(report, output, indent=2)
        output.write("\n")
        output.truncate()
        output.flush()
        os.fsync(output.fileno())

    save()
    try:
        report["revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
        report["revision_scope"] = "driver and journal checkout, engine identified by SHA-256"
        report["sha256"] = {p.name: sha(p) for p in (SOURCE, METER, Path(__file__), engine)}
        report["cc"] = subprocess.check_output(["cc", "--version"], text=True).splitlines()[0]
        with tempfile.TemporaryDirectory(prefix="stream-ledger-") as name:
            work = Path(name)
            report["delivery_sha256"] = build(engine, work)
            cycle = b",".join(posting(j) for j in range(CYCLE))
            for case in CASES:
                row = dict(name=case.name, target=case.target, valid_prefix=case.valid_rows, passed=False)
                report["attempts"].append(row)
                save()
                try:
                    observe(work, case, cycle, row)
                except Exception as exc:
                    row["error"] = repr(exc)
                save()
        attempts = report["attempts"]
        report["same_replay_input"] = (attempts[0].get("input_sha256") is not None
                                       and attempts[0]["input_sha256"] == attempts[-1].get("input_sha256"))
        report["passed"] = all(row["passed"] for row in attempts) and report["same_replay_input"]
    except Exception as exc:
        report["error"] = repr(exc)
        if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
            report["stderr"] = (exc.stderr or b"").decode("utf-8", "backslashreplace")
    save()
    return report["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "linux" or args.out.exists():
        parser.error("Linux and a fresh output path are required")
    with args.out.open("x", encoding="utf-8") as output:
        return 0 if run(args.engine.resolve(), output) else 1


if __name__ == "__main__":
    sys.exit(main())
