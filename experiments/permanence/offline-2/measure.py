"""One-shot pure B offline supplement; run only on a fresh study runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MAC_POLICY = "(version 1) (allow default) (deny network*) (deny process-fork) (deny process-exec*)"


def invoke(argv, work, env=None, stdin=""):
    try:
        p = subprocess.run(argv, cwd=work, env=env, input=stdin.encode("utf-8"),
                           capture_output=True, timeout=40, check=False)
        return {"status": p.returncode, "stdout": p.stdout.decode("utf-8", "backslashreplace"),
                "stderr": p.stderr.decode("utf-8", "backslashreplace")}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": None, "error": str(exc)}


def restricted(image, args, work, system, stdin=""):
    # On macOS and Windows the driver can use Python, but the B processes
    # cannot start any child interpreter, including one named by absolute path.
    empty_env = {"PATH": str(work / "absent"), "HOME": str(work), "TMPDIR": str(work),
                 "TEMP": str(work), "TMP": str(work)}
    if system == "windows":
        empty_env["SystemRoot"] = os.environ["SystemRoot"]
        return invoke([work / image, *args], work, empty_env, stdin)
    if system == "macos":
        # sandbox-exec itself must exec the measured image once. Keep all other
        # executable paths denied, including posix_spawn of an absolute host.
        program = json.dumps(str(work / image))
        policy = f"{MAC_POLICY} (allow process-exec* (literal {program}))"
        return invoke(["/usr/bin/sandbox-exec", "-p", policy, work / image, *args], work, empty_env, stdin)
    # The new PID namespace provides only the child's /proc/self/exe. No hosts,
    # OS userspace libraries or resolvers are copied into the filesystem.
    return invoke(["sudo", "-n", shutil.which("unshare"), "--net", "--pid", "--fork",
                   "--mount", f"--mount-proc={work / 'proc'}", shutil.which("chroot"),
                   work, "/" + image, *args], work, stdin=stdin)


def measure(report, engine, control, work, platform_id):
    expected_system, expected_arch = platform_id.split("-")
    system = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}[platform.system()]
    # Windows ARM may run the x64 Python driver. Check the actual binary and
    # runner hardware rather than trusting the interpreter's architecture.
    runner_arch = {"ARM64": "arm64", "X64": "amd64"}.get(os.environ["RUNNER_ARCH"])
    target_os = "darwin" if system == "macos" else system
    report["go_build"] = subprocess.check_output(["go", "version", "-m", str(engine)], text=True)
    metadata = {line.strip() for line in report["go_build"].splitlines()}
    if ((system, runner_arch) != (expected_system, expected_arch)
            or f"build\tGOARCH={expected_arch}" not in metadata or f"build\tGOOS={target_os}" not in metadata
            or "build\tCGO_ENABLED=0" not in metadata):
        raise ValueError(f"Native engine/runner mismatch for {platform_id}")
    report["system"] = platform.platform()
    suffix = ".exe" if system == "windows" else ""
    images = {role: "permanence-" + role + suffix for role in ("engine", "product")}
    catalog = ROOT / "b_lang/editions/catalog.json"
    cases = json.loads((HERE / "cases.json").read_bytes())
    # Git blob bytes are stable even on Windows checkouts with autocrlf.
    canonical = subprocess.check_output(["git", "show", "HEAD:b_lang/editions/catalog.json"], cwd=ROOT)
    report["catalog_sha256"] = hashlib.sha256(canonical).hexdigest()
    if report["catalog_sha256"] != cases["edition_catalog_sha256"] or json.loads(canonical) != json.loads(catalog.read_bytes()):
        raise ValueError("Frozen edition catalog changed; register its additional historical cases first")

    (work / "proc").mkdir()
    for name in images.values():
        shutil.copy2(control, work / name)
    # An external IP avoids OS-specific loopback exceptions. Each lane uses the
    # same numeric address on both sides of its positive and negative control.
    address = socket.getaddrinfo("github.com", 443, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    controls = {"connect": f"{address}:443", "spawn": str(Path(sys.executable).resolve())}
    report["control_target"] = controls
    for op, arg in controls.items():
        report["controls"]["unrestricted-" + op] = invoke([work / images["engine"], op, arg], work)
    if system == "windows":
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", str(HERE / "firewall.ps1"), "-Study", str(work)],
                       check=True, timeout=90)
        # Import using an explicit path as the harness is launched in isolated mode.
        import importlib.util
        spec = importlib.util.spec_from_file_location("windows_job", HERE / "windows_job.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.limit_driver_and_child()
    for name in images.values():
        for op, arg in controls.items():
            report["controls"][name + "-" + op] = restricted(name, [op, arg], work, system)
    for key, result in report["controls"].items():
        required = 0 if key.startswith("unrestricted-") else 41
        if result["status"] != required:
            raise ValueError(f"Isolation control failed: {key}")
    for name in images.values():
        (work / name).unlink()
    shutil.copy2(engine, work / images["engine"])
    for name, source in cases["files"].items():
        (work / name).write_bytes(source.encode("utf-8"))
    for name, role, args, stdin, expected in cases["steps"]:
        if role == "product":
            for entry in work.iterdir():
                if entry.is_file() and entry.name != images["product"]:
                    entry.unlink()
        argv = [arg.format(product=images["product"]) for arg in args]
        row = restricted(images[role], argv, work, system, stdin)
        row.update(id=name, image=role, args=argv, passed=(row["status"] == 0 and row["stdout"] == expected))
        report["steps"].append(row)
    report["passed"] = all(row["passed"] for row in report["steps"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    args = parser.parse_args()
    if (os.getenv("GITHUB_REF") != "refs/heads/measure/permanence-offline-2"
            or os.getenv("GITHUB_RUN_ATTEMPT") != "1" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        parser.error("requires first attempt on the registered branch of a disposable hosted runner")
    with args.out.open("x", encoding="utf-8") as file:
        report = {"run_id": os.environ["GITHUB_RUN_ID"], "head_sha": os.environ["GITHUB_SHA"],
                  "attempt": 1, "platform": args.platform, "controls": {}, "steps": [], "passed": False}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                measure(report, args.engine, args.control, Path(tmp).resolve(), args.platform)
        except Exception as exc:
            report["error"] = str(exc)
            report["passed"] = False
        json.dump(report, file, indent=2)
        file.write("\n")
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
