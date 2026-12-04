"""Exploratory Hive launch comparison; not a permanence/cost study runner."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import signal
import statistics
import subprocess
import tempfile
from time import perf_counter_ns


PHASES = ("archive_open", "manifest_check", "cache_stage", "cache_plan",
          "cache_payloads", "cache_publish", "launch_record", "launch_handoff")


def cold_phases(log, startup_ms, *, child_started=False):
    """Report disjoint intervals; the residual is not a direct child timer."""
    phases = (*PHASES, "child_started") if child_started else PHASES
    rows = [line.split(b"\t") for line in log.splitlines() if line.startswith(b"BEE_HIVE_TIMING\t")]
    if any(len(row) != 3 for row in rows) or [row[1].decode() for row in rows] != list(phases):
        raise RuntimeError("The engine did not report the complete cold Hive launch trace")
    times = [int(row[2]) / 1e6 for row in rows]
    if times[0] < 0 or times != sorted(times) or times[-1] > startup_ms:
        raise RuntimeError("Unexpected cold Hive timer ordering")
    return {**{name: end - start for name, start, end in zip(phases, [0, *times], times)},
            "outside_trace_ms": startup_ms - times[-1]}

def stop_process_tree(process):
    if os.name == "nt":
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        subprocess.run([taskkill, "/F", "/T", "/PID", str(process.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=10)


def isolated_env(root, cache, parent=None):
    if parent is None:
        parent = os.environ
    env = {"HOME": str(root), "PATH": str(root), "BPACK_CACHE": str(cache)}
    if "SystemRoot" in parent:
        # Windows needs its loader's own directory, but not ambient interpreters.
        env.update(SystemRoot=parent["SystemRoot"], USERPROFILE=str(root),
                   TEMP=str(root), TMP=str(root))
    return env


def archive_digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def measure(command, env, cwd, ready, expected, timeout, *, phases=False, before_call=None):
    def read_markers(stream):
        first_at = None
        if before_call is not None:
            line = stream.readline()
            first_at = perf_counter_ns()
            if line.rstrip(b"\r\n") != before_call:
                raise RuntimeError(f"Unexpected pre-call marker: {line!r}")
        line = stream.readline()
        return first_at, line, perf_counter_ns()

    with tempfile.TemporaryFile() as errors, ThreadPoolExecutor(max_workers=1) as pool:
        start = perf_counter_ns()
        with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=errors, start_new_session=os.name == "posix") as process:
            try:
                first_at, line, ready_at = pool.submit(read_markers, process.stdout).result(timeout=timeout)
                if line.rstrip(b"\r\n") != ready:
                    raise RuntimeError(f"Unexpected readiness marker: {line!r}")
                send_at = perf_counter_ns()
                output, _ = process.communicate(b"go\n", timeout=timeout)
                end = perf_counter_ns()
                if process.returncode or output.rstrip(b"\r\n") != expected:
                    raise RuntimeError(f"Exit {process.returncode}, unexpected output: {output!r}")
                result = {"startup_ms": (ready_at - start) / 1e6,
                          "work_ms": (end - send_at) / 1e6}
                if first_at is not None:
                    result["to_pre_call_ms"] = (first_at - start) / 1e6
                    result["pre_call_to_ready_ms"] = (ready_at - first_at) / 1e6
                if phases:
                    errors.seek(0)
                    result["phases_ms"] = cold_phases(
                        errors.read(), result["startup_ms"], child_started=os.name == "nt"
                    )
                    if first_at is not None:
                        # Keep the observer-based residual separate from the Go phases.
                        result["outside_to_pre_call_ms"] = (
                            result["phases_ms"]["outside_trace_ms"] - result["pre_call_to_ready_ms"]
                        )
                        if result["outside_to_pre_call_ms"] < 0:
                            raise RuntimeError("The launch trace ended after the pre-call marker")
                return result
            except (TimeoutError, subprocess.TimeoutExpired, RuntimeError) as error:
                stop_process_tree(process)
                errors.seek(0)
                raise RuntimeError(f"{error}: {errors.read(4096).decode(errors='replace')}") from error


def inspect_target(engine, hive, env, cwd, timeout):
    cmd = [engine, "inspect", hive]
    manifest = json.loads(subprocess.check_output(cmd, env=env, cwd=cwd, timeout=timeout))
    os_name, machine = platform.system().lower(), platform.machine().lower()
    arch = {"x86_64": "amd64", "x64": "amd64", "aarch64": "arm64"}.get(machine, machine)
    target = next((t for t in manifest["targets"] if (t["os"], t["arch"]) == (os_name, arch)), None)
    if not target or target["entry"] == "@bir":
        raise RuntimeError("The diagnostic requires a hosted target for this computer")
    return target


def native_command(engine, hive, target, env, cwd, timeout):
    start = perf_counter_ns()
    subprocess.run([engine, "prepare", hive], cwd=cwd, env=env, stdout=subprocess.DEVNULL,
                   check=True, timeout=timeout)
    prepare_ms = (perf_counter_ns() - start) / 1e6
    cache = Path(env["BPACK_CACHE"])
    roots = [p for p in (cache / "targets").iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise RuntimeError("Expected exactly one target in the new private diagnostic cache")
    root, = roots
    args = [str(root / item[6:]) if item.startswith("@file:") else item
            for item in (target["args"] or [])]
    return ([str(root / target["entry"]), *args], {
        **env, "BPACK_ROOT": str(root), "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"
    }), prepare_ms


def compare(args):
    with tempfile.TemporaryDirectory(prefix="hive-paired-launch-") as directory:
        root = Path(directory)
        cache = root / "warm"
        env = isolated_env(root, cache)
        engine, hive = args.engine.resolve(), args.hive.resolve()
        digest = archive_digest(hive)
        target = inspect_target(engine, hive, env, root, args.timeout)
        direct, _ = native_command(engine, hive, target, env, root, args.timeout)
        wrapped = ([str(engine), "run", str(hive)], env)
        rng = random.Random(args.seed)
        cold_rng = random.Random(args.seed ^ 0xBEE)
        ready, expected = args.ready.encode(), args.expected.encode()
        before_call = args.before_call.encode() if args.before_call else None
        metrics = ("startup_ms", "work_ms")
        if before_call:
            metrics += ("to_pre_call_ms", "pre_call_to_ready_ms")
        cases = []
        for i in range(args.pairs):
            groups = [("wrapped", [direct, wrapped]), ("direct_control", [direct, direct])]
            rng.shuffle(groups)
            record = {"pair": i + 1}
            for label, commands in groups:
                order = [0, 1]
                rng.shuffle(order)
                results = {j: measure(*commands[j], root, ready, expected, args.timeout, before_call=before_call)
                           for j in order}
                record[label] = {"reference_first": order[0] == 0,
                                 "reference": results[0], "comparison": results[1]}
            if i < args.cold:
                order = ["cold", "fresh_direct"] if args.fresh_direct else ["cold"]
                cold_rng.shuffle(order)
                if args.fresh_direct:
                    record["cold_order"] = order
                for arm in order:
                    if arm == "cold":
                        cold_env = {**env, "BPACK_CACHE": str(root / f"cold-{i}")}
                        if args.cold_phases:
                            cold_env["BEE_HIVE_TIMING"] = "1"
                        record[arm] = measure(
                            wrapped[0], cold_env, root, ready, expected, args.timeout,
                            phases=args.cold_phases, before_call=before_call,
                        )
                    else:
                        # Both arms have a new cache, not just a new target in a
                        # prepopulated object cache. Count preparation separately.
                        fresh_env = {**env, "BPACK_CACHE": str(root / f"prep-{i}")}
                        command, prepare_ms = native_command(
                            engine, hive, target, fresh_env, root, args.timeout,
                        )
                        row = measure(*command, root, ready, expected, args.timeout,
                                      before_call=before_call)
                        row["prepare_ms"] = prepare_ms
                        row["prepare_plus_startup_ms"] = prepare_ms + row["startup_ms"]
                        record[arm] = row
            cases.append(record)
        medians = {}
        for label in ("wrapped", "direct_control"):
            medians[label] = {metric: {role: statistics.median(
                pair[label][role][metric] for pair in cases
            ) for role in ("reference", "comparison")} for metric in metrics}
        if args.cold:
            cold_metrics = metrics + (("outside_to_pre_call_ms",) if args.cold_phases and before_call else ())
            medians["cold"] = {metric: statistics.median(
                pair["cold"][metric] for pair in cases if "cold" in pair
            ) for metric in cold_metrics}
        if args.fresh_direct:
            fresh_pairs = [pair for pair in cases if "fresh_direct" in pair]
            medians["fresh_direct"] = {metric: statistics.median(
                pair["fresh_direct"][metric] for pair in fresh_pairs
            ) for metric in (*metrics, "prepare_ms", "prepare_plus_startup_ms")}
            # Pair within the same iteration, not across the two arm medians.
            medians["cold_minus_fresh_total_ms"] = statistics.median(
                pair["cold"]["startup_ms"] - pair["fresh_direct"]["prepare_plus_startup_ms"]
                for pair in fresh_pairs
            )
        if args.cold_phases:
            phase_names = next(pair["cold"]["phases_ms"] for pair in cases if "cold" in pair)
            medians["cold_phases_ms"] = {name: statistics.median(
                pair["cold"]["phases_ms"][name] for pair in cases if "cold" in pair
            ) for name in phase_names}
        if archive_digest(hive) != digest:
            raise RuntimeError("The Hive archive changed during measurement")
    return {"platform": platform.platform(), "archive_sha256": digest,
            "seed": args.seed, "medians": medians, "pairs": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("hive", type=Path)
    parser.add_argument("--ready", required=True, help="exact first stdout line before reading stdin")
    parser.add_argument("--before-call", help="optional stdout marker emitted before the first library call")
    parser.add_argument("--expected", required=True, help="expected stdout after readiness")
    parser.add_argument("--pairs", type=int, default=14)
    parser.add_argument("--cold", type=int, default=3, help="number of separate empty-cache launches")
    parser.add_argument("--fresh-direct", action="store_true", help="pair cold launches with freshly prepared payloads launched directly")
    parser.add_argument("--cold-phases", action="store_true", help="trace launcher phases in cold runs only")
    parser.add_argument("--seed", type=int, default=20261203)
    parser.add_argument("--timeout", type=float, default=60, help="timeout per subprocess phase")
    args = parser.parse_args()
    if args.pairs < 1 or not 0 <= args.cold <= args.pairs or args.timeout <= 0:
        parser.error("require pairs >= 1, 0 <= cold <= pairs, and timeout > 0")
    if (args.cold_phases or args.fresh_direct) and args.cold == 0:
        parser.error("--cold-phases and --fresh-direct need at least one cold launch")
    print(json.dumps(compare(args), indent=2))


if __name__ == "__main__":
    main()
