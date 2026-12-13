"""Replay both fixed compileTheme edits against the original 48-case oracle."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
COMMIT = "89003834e56afa9463e695aa68b8fa451a00a15d"
SOURCE = "bd0b0e5281101b051b4cd5a94a902d6001c8f649a9777c881c1c3c13fe22a079"
FOCUS = "c6b0fbfecab3057ca8cb91321310da1f1e6b6b70dd2f82e89c8da7faebd19cef"
THEME = "b7d791199c6cd54681c51ee28f3be9af8875c94733c798f83fe3cb9499072ed1"
PATCHES = {"full": "68ee7dd22a80ed3e1ab4e14c5378d90c46ff48654a777f501ca9bcb34ff5c018",
           "focus": "8dcce442ea0a884623200fc66cd7160493e77f15cad1766418c5051802d89b84"}
# Ordered pairs from the original harness (SHA-256
# 6f73a4f45d00a239336454b264718751cd56c49b24952a331b96e7331d49a0d3).
PAIRS = "669bbdf82c8cf9c11a3125858e2639513737ca5ddee0ce2ba274e59b51b18a8f"
REFERENCE = "ab215a5574f3f38c7138cc2cefded49b7ceacc2cf8fa1c0127b0848c24591e79"


def pinned(data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch, expected {expected}")
    return data


def original(name, expected):
    data = subprocess.check_output(["git", "-C", REPO, "show", f"{COMMIT}:design/pollen/{name}"], timeout=15)
    return pinned(data, expected)


def encode(items):
    return json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode()


def convert(src):
    lines = src.split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].split() == ["pollen", "1", "notes"]:
        lines[first] = "pollen 1"
        for i in range(first + 1, len(lines)):
            lines[i] = re.sub(r"(^|[ \t])//.*$", "", lines[i])
    return "\n".join(lines)


def inputs(theme):
    notes = "pollen 1 notes\n"
    simple = "require UnitTest\nrole UnitTest bg=#FFFFFF color=#000000\n"
    cases = [
        theme,
        "pollen 1\n// old\n" + simple,
        "pollen 1\n" + simple,
        "pollen 1\n" + simple + "// end\n",
        "pollen 1 // bad\n" + simple,
        "pollen 1 notes extra\n" + simple,
        "pollen 1 NOTES\n" + simple,
        "pollen 2\n" + simple,
        "// ahead\n" + notes + simple,
        "",
        notes,
        notes + "// x\n",
        notes + "  //bad\n" + simple,
        notes + " \t//x\n" + simple + " // ok\n",
        "\n\t pollen\t1   notes  \r\n\t//x\r\n" + simple.replace("\n", "\r\n"),
        notes + simple.replace("UnitTest\n", "UnitTest // c\n"),
        notes + simple.replace("000000", "000000//text"),
        notes + simple.replace("000000", "000000\t//text"),
        notes + simple + "role Missing bg=bad // this\n",
        notes + "//x\nrequire UnitTest\n//x\nrole UnitTest color=invalid\n",
        notes + "require Test //\nrole Test bg=#FFFFFF color=#FFFFFF // 42\n",
        notes + "require UnitTest\nrole UnitTest bg=https://example.com\n",
        notes + "\n//x\n" + theme.split("\n", 1)[1],
        notes + "\n".join(line + " // 👍" if line else " // över" for line in theme.splitlines()[1:]),
    ]
    pairs = [(prefix + case, prefix + convert(case)) for prefix in ("", "render html Test\n") for case in cases]
    pinned(encode(pairs), PAIRS)
    return pairs


def replay(bee, tokens, work):
    tokenizer = spec = None
    if tokens:
        import tiktoken
        from importlib.metadata import version
        tokenizer = tiktoken.get_encoding("o200k_base")
        spec = dict(package="tiktoken", version=version("tiktoken"), encoding=tokenizer.name, method="encode_ordinary")

    def size(data):
        result = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if tokenizer:
            result["tokens"] = len(tokenizer.encode_ordinary(data.decode()))
        return result

    def run(*args, raw=b""):
        proc = subprocess.run([bee, *args], input=raw, cwd=work, capture_output=True, timeout=10,
                              env={"PATH": "", "HOME": str(work), "TMPDIR": str(work)})
        if proc.returncode or proc.stderr:
            raise RuntimeError((args, proc.returncode, proc.stderr[:250]))
        return proc.stdout

    source = original("compiler.bee", SOURCE)
    pairs = inputs(original("theme.pollen", THEME).decode())
    patches = {name: pinned((HERE / f"{name}.json").read_bytes(), pin) for name, pin in PATCHES.items()}
    (work / "input.bee").write_bytes(source)
    run("build", "input.bee", "--target", "hive", "-o", "reference.hive")
    expected = [run("run", "reference.hive", raw=old.encode()) for _, old in pairs]
    pinned(encode([data.decode() for data in expected]), REFERENCE)
    focus = pinned(run("bir", "focus", "input.bee", "compileTheme"), FOCUS)
    context = {"full": source, "focus": focus}
    results = {}
    for name, patch in patches.items():
        (work / "patch.json").write_bytes(patch)
        candidate = run("bir", "edit", "input.bee", "patch.json")
        pinned((work / "input.bee").read_bytes(), SOURCE)
        if b"fn compileTheme" not in candidate or candidate == source:
            raise ValueError(f"invalid edit for {name}")
        (work / "candidate.bee").write_bytes(candidate)
        target = f"{name}.hive"
        run("build", "candidate.bee", "--target", "hive", "-o", target)
        failed = [i for i, (new, _) in enumerate(pairs) if run("run", target, raw=new.encode()) != expected[i]]
        results[name] = dict(passed=len(pairs) - len(failed), failed_indices=failed, context=size(context[name]),
                             patch=size(patch), candidate_sha256=hashlib.sha256(candidate).hexdigest())
    return dict(commit=COMMIT, cases=len(pairs), distinct_reference_outputs=len(set(expected)),
                tokenizer=spec, results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", required=True, type=Path)
    parser.add_argument("--tokens", action="store_true", help="count context and patch tokens with o200k_base")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bee-pollen-edit-") as dirname:
        report = replay(args.bee.resolve(strict=True), args.tokens, Path(dirname))
    print(json.dumps(report))
    return int(any(r["failed_indices"] for r in report["results"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
