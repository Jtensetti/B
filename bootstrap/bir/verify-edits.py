"""End-to-end tests for a relocated Bee CLI, including statement boundaries and effects."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


PREFIX = 'let prefix = "Före ☕"'
HEADER = "fn amount(n: Int) -> Int pure requires n >= 0 ensures result > n ="
REPORT = "fn report(n: Int) -> Text = prefix + spell(amount(n))"
INPUT = "let value: Int = read_json(read_input())"
PRINT = "print report(value)"
TAIL = "let last = amount(2)"
ORIGINAL = [PREFIX, "", HEADER, "    let step = 1", "    n + step", REPORT, INPUT, PRINT, TAIL]
REPLACEMENT = 'let prefix = "Efter 🐝 "'
NEW_AMOUNT = HEADER + " n + 4"
BOM = "\ufeff"


def require(condition, *details):
    if not condition:
        raise AssertionError(details)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def snapshot(work):
    files = {}
    for path in work.iterdir():
        require(path.is_file() and not path.is_symlink(), "unexpected output", path.name)
        st = path.stat()
        files[path.name] = (st.st_size, st.st_mtime_ns, st.st_mode, digest(path.read_bytes()))
    return files


def verify(bee, root):
    exe = root / ("bee.exe" if os.name == "nt" else "bee")
    shutil.copy(bee, exe)
    work = root / "Granskning Å"
    work.mkdir()
    env = dict(os.environ, PATH="", HOME=str(work), TMPDIR=str(work), TEMP=str(work), TMP=str(work))
    source = work / "pris 🐝.bee"
    patch = work / "förslag.json"
    candidate = work / "ändring.bee"
    calls = {"focus": 0, "edit": 0, "rejected": 0, "recompiled": 0}

    def invoke(*args, reject=False, stdin=None, creates=None):
        before = snapshot(work)
        # Keep the pipe open and empty for analysis. An accidental read_input()
        # by either CLI command or by the inspected program would block.
        with tempfile.TemporaryFile(dir=root) as out, tempfile.TemporaryFile(dir=root) as err:
            with subprocess.Popen(
                [str(exe), *args], cwd=work, env=env, stdin=subprocess.PIPE, stdout=out, stderr=err
            ) as proc:
                try:
                    if stdin is not None:
                        proc.stdin.write(stdin)
                        proc.stdin.close()
                    code = proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise AssertionError(("blocked while inspecting", args))
            out.seek(0)
            err.seek(0)
            stdout, stderr = out.read(65537), err.read(65537)
        require(max(len(stdout), len(stderr)) <= 65536, "output too large", args)
        after = snapshot(work)
        if creates:
            require(creates not in before and after.pop(creates)[0] > 0, "missing output", creates)
        require(before == after, "unexpected write", args, before, after)
        if reject:
            require(
                code == 1 and not stdout and stderr.startswith(b"E_") and b"panic" not in stderr.lower(),
                "expected clean rejection",
                args,
                code,
                stdout[:160],
                stderr[:160],
            )
            if args[0] == "run":
                require(stderr.startswith(b"E_CONTRACT:") and b"amount" in stderr, "wrong fault", stderr)
            calls["rejected"] += 1
        else:
            require(code == 0 and not stderr, args, code, stdout[:160], stderr[:160])
        return stdout

    def focus(*names, reject=False):
        calls["focus"] += 1
        return invoke("bir", "focus", source.name, *names, reject=reject)

    def edit(payload, reject=False):
        patch.write_bytes(payload if isinstance(payload, bytes) else encode(payload))
        calls["edit"] += 1
        return invoke("bir", "edit", source.name, patch.name, reject=reject)

    def change(index, text):
        return {"index": index, "source": text}

    def request(*edits):
        return {"schema": "bir.edit/1", "source_sha256": digest(source.read_bytes()), "edits": list(edits)}

    def exercise(raw, trial):
        # Execution is intentional here and occurs only after exact comparison.
        candidate.write_bytes(raw)
        output = "result%d.comb" % trial
        invoke(
            "build",
            candidate.name,
            "--edition",
            "0.39-preview",
            "--target",
            "comb",
            "-o",
            output,
            creates=output,
        )
        for value in (0, 38):
            got = invoke("run", output, stdin=str(value).encode())
            require(got == ("Efter 🐝 %d\n" % (value + 4)).encode(), "wrong behavior", value, got)
        invoke("run", output, stdin=b"-1", reject=True)
        calls["recompiled"] += 1

    # These line numbers and dependency edges are independent of Bee output.
    for trial, (bom, nl, final) in enumerate(
        [("", "\n", "\n"), (BOM, "\r\n", ""), (BOM, "\n", ""), ("", "\r\n", "\r\n")]
    ):

        def wire(lines):
            return (bom + nl.join(lines) + final).encode()

        raw = wire(ORIGINAL)
        source.write_bytes(raw)
        expected = {
            "schema": "bir.focus/1",
            "source_sha256": digest(raw),
            "changed": ["amount", "prefix"],
            "statements": [
                [0, "let", "prefix", 1, 1, bom + PREFIX + nl],
                [1, "fn", "amount", 3, 5, nl.join(ORIGINAL[2:5]) + nl],
                [2, "fn", "report", 6, 6, REPORT + nl],
                [4, "print", "", 8, 8, PRINT + nl],
                [5, "let", "last", 9, 9, TAIL + final],
            ],
        }
        view = json.loads(focus("amount", "prefix"))
        require(view == expected, "wrong source spans", view, expected)
        ids = {row[2]: row[0] for row in view["statements"]}
        # Returning exact focused strings must preserve BOM and line endings once.
        if bom:
            same = request(*(change(row[0], row[5]) for row in view["statements"][:2]))
            require(edit(same) == raw, "round-trip altered source bytes", trial)
        reverse = request(change(ids["amount"], NEW_AMOUNT), change(ids["prefix"], REPLACEMENT))
        got = edit(reverse)
        require(
            got == wire([REPLACEMENT, "", NEW_AMOUNT, REPORT, INPUT, PRINT, TAIL]),
            "changed bytes outside edits",
            trial,
            got,
        )
        exercise(got, trial)
        last = "let last = amount(99)"
        # Even an incoming terminator follows the original source boundary.
        suffix = "\n" if nl == "\r\n" else "\r\n"
        require(
            edit(request(change(ids["last"], last + suffix))) == wire(ORIGINAL[:-1] + [last]),
            "final line terminator changed",
            trial,
        )

    raw = ("\n".join(ORIGINAL) + "\n").encode()
    source.write_bytes(raw)
    for names in [(), ("missing",), ("amount", "missing"), ("amount", "amount")]:
        focus(*names, reject=True)
    valid = change(1, NEW_AMOUNT)
    good = request(valid)
    for payload in [
        b"{",
        b"[]",
        b"{}",
        encode(good) + b"{}",
        dict(good, schema="bir.edit/2"),
        dict(good, extra=True),
        request(dict(valid, extra=True)),
        request(),
        request(valid, valid),
        request({"source": REPLACEMENT}),
        request(change(None, REPLACEMENT)),
        encode(good).replace(b'"index":1', b'"index":0,"index":1'),
        request(change(-1, NEW_AMOUNT)),
        request(change(6, NEW_AMOUNT)),
        request(change(True, NEW_AMOUNT)),
        request(change(1, "")),
        request(change(1, " \t")),
        request(change(4, 'print "unexpected"')),
        request(change(1, HEADER + " missing")),
        request(valid, change(0, "let prefix = missing")),
    ]:
        edit(payload, reject=True)

    # All of these replacements compile independently. Require the policy
    # itself to catch changed interfaces, contracts, effects or extra code.
    for index, start, end, text in [
        (2, 5, 6, "fn report(n: Int) -> Int = amount(n)"),
        (1, 2, 5, NEW_AMOUNT.replace("n >= 0", "n >= 1")),
        (1, 2, 5, NEW_AMOUNT.replace("result > n", "result >= n")),
        (3, 6, 7, "let value: Int = 0"),
        (2, 5, 6, "fn report(n: Int) -> Text = prefix + spell(n)"),
        (5, 8, 9, "let renamed = amount(2)"),
        (0, 0, 1, REPLACEMENT + "\nlet unexpected = 7"),
        (5, 8, 9, TAIL + '\nprint "unexpected"'),
    ]:
        candidate.write_bytes(("\n".join(ORIGINAL[:start] + [text] + ORIGINAL[end:]) + "\n").encode())
        invoke("check", candidate.name)
        edit(request(change(index, text)), reject=True)

    # A single unrelated byte invalidates the previously valid patch.
    source.write_bytes(raw + b"\n")
    edit(good, reject=True)
    # The direct read disappears while the call and full effect set are
    # unchanged. Looking only at the transitive closure would accept this.
    reader = "fn sensor() -> Text = read_input()\n"
    direct = "fn direct() -> Text = read_input() + sensor()"
    indirect = "fn direct() -> Text = sensor()"
    source.write_text(reader + direct + "\nprint direct()\n", encoding="utf-8")
    candidate.write_text(reader + indirect + "\nprint direct()\n", encoding="utf-8")
    invoke("check", candidate.name)
    edit(request(change(1, indirect)), reject=True)

    source.write_bytes(b"let n = missing\n")
    focus("n", reject=True)
    edit(request(change(0, "let n = 7")), reject=True)
    source.write_bytes(b"record Box { n: Int }\nlet n = 7\n")
    focus("Box", reject=True)
    edit(request(change(0, "record Box { z: Int }")), reject=True)
    return calls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bee", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(verify(args.bee.resolve(strict=True), Path(tmp).resolve()), sort_keys=True))


if __name__ == "__main__":
    main()
