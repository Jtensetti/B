"""Cross-check standalone Bee modules, linking, diagnostics and portable Hive outputs."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


EDITION = ("--edition", "0.39-preview")
LIBRARIES = ("--library", "fees=fees.comb", "--library", "cuts=cuts.comb")
FEES = """fn adjust(n: Int) -> Int = n * 2
fn cart(items: List[Int]) -> List[Int] = items + [7]
fn prices(items: Dict[Text, Int]) -> Dict[Text, Int] = items
fn optional(value: Option[Int]) -> Option[Int] = value
"""
LINKED = """print fees.adjust(cuts.adjust(6))
print total(fees.cart([1, 2]))
let data = fees.prices({"a": 8})
print data["a"] ?? 0
print fees.optional([6][0]) ?? 11
print fees.optional([6][1]) ?? 11
"""
LOCAL = 'import "./fees" as f\n'
NESTED = 'import "./sub/quote.bee" as q\nprint q.quote(20)\n'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def invoke(root, tool, *args, stdout=b"", error=None):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        env.update(PATH="", HOME=temp, USERPROFILE=temp, TMPDIR=temp, TEMP=temp, TMP=temp,
                   NO_EMOJI="1", BPACK_CACHE=str(Path(temp) / "cache"))
        result = subprocess.run([tool, *args], input=b"", env=env, cwd=root,
                                capture_output=True, timeout=30)
    good = (result.returncode == 0 and not result.stderr if error is None else
            result.returncode == 1 and result.stderr.startswith((error + ":").encode()))
    require(good and result.stdout == stdout,
            f"{tool.name} {args} expected {error or stdout!r}, got {result.returncode}, "
            f"{result.stdout[:200]!r}, {result.stderr[:200]!r}")


def source(root, name, text):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def positive(root, engine, bee, name, text, expected, libs=()):
    app = source(root, name + ".bee", text)
    products = []
    for label, tool in (("engine", engine), ("bee", bee)):
        comb = root / f"{name}-{label}.comb"
        options = (app, *EDITION, *libs)
        invoke(root, tool, "check", *options)
        invoke(root, tool, "run", *options, stdout=expected)
        invoke(root, tool, "build", *options, "--target", "comb", "-o", comb)
        invoke(root, engine, "check", comb)
        products.append(comb.read_bytes())
    version = 3 if libs else 2
    require(json.loads(products[0])["version"] == version, f"{name}: expected Comb v{version}")
    require(products[0] == products[1], f"{name}: Comb differs from seed")
    hive = root.parent / (name + ".hive")
    invoke(root, bee, "build", app, *EDITION, *libs, "--target", "hive", "-o", hive)
    return hive, expected


def reject(root, tools, name, text, code, libs=()):
    app = source(root, name + ".bee", text)
    output = root / "forbidden.comb"
    for tool in tools:
        for action in ("build", "check", "run"):
            flags = ("--target", "comb", "-o", output) if action == "build" else ()
            invoke(root, tool, action, app, *EDITION, *libs, *flags, error=code)
            require(not output.exists(), f"{name}: failed build wrote an output")


def verify(engine, bee, work):
    root = work / "sources"
    root.mkdir()
    # The seed builds independent provider files. Remove their sources before linking.
    for name, text in (("fees", FEES), ("cuts", "fn adjust(n: Int) -> Int = n - 1\n")):
        path = source(root, name + ".bee", text)
        invoke(root, engine, "build", path, *EDITION, "--target", "comb", "-o", name + ".comb")
        path.unlink()
    linked = positive(root, engine, bee, "linked", LINKED, b"10\n10\n8\n6\n11\n", LIBRARIES)
    tools = (engine, bee)
    for name, expr, code in (
        ("wrong-scalar", 'fees.adjust("bad")', "E_TYPE"),
        ("wrong-list", 'fees.cart(["bad"])', "E_TYPE"),
        ("wrong-dict", 'fees.prices({"a": "bad"})', "E_TYPE"),
        ("wrong-option", 'fees.optional("bad") ?? 0', "E_TYPE"),
        ("wrong-arity", "fees.adjust(1, 2)", "E_ARITY"),
        ("unknown", "fees.missing(4)", "E_NAME"),
    ):
        reject(root, tools, name, f"print {expr}\n", code, LIBRARIES)
    reject(root, tools, "duplicate-library", "print fees.adjust(4)\n", "E_USAGE",
           ("--library", "fees=fees.comb", "--library", "fees=cuts.comb"))
    reject(root, tools, "missing-library", "print fees.adjust(4)\n", "E_IO",
           ("--library", "fees=missing.comb"))

    # Two distinct fees.bee files detect resolution against the wrong directory.
    source(root, "fees", "fn adjust(n: Int) -> Int = 0\n")
    source(root, "fees.bee", "fn adjust(n: Int) -> Int = n + 2\n")
    source(root, "sub/fees.bee", "fn adjust(n: Int) -> Int = n * 2\n")
    source(root, "sub/quote.bee", LOCAL + "fn quote(n: Int) -> Int = f.adjust(n) + 1\n")
    local = positive(root, engine, bee, "local", LOCAL + "print f.adjust(4)\n", b"6\n")
    nested = positive(root, engine, bee, "nested", NESTED, b"41\n")
    mixed = positive(root, engine, bee, "mixed", LOCAL + "print fees.adjust(f.adjust(3))\n",
                     b"10\n", LIBRARIES)
    source(root, "sub/second.bee", LOCAL + "fn quote(n: Int) -> Int = f.adjust(n) - 1\n")
    diamond = positive(root, engine, bee, "diamond",
                       'import "./sub/second" as j\nimport "./sub/quote.bee" as q\n'
                       'print j.quote(q.quote(4))\nprint "q.quote(4)"\n', b"17\nq.quote(4)\n")
    source(root, "a.bee", 'import "./b" as b\nfn first(n: Int) -> Int = b.next(n)\n')
    source(root, "b.bee", 'import "./a.bee" as a\nfn next(n: Int) -> Int = a.first(n)\n')
    for name, text, code in (
        ("cycle", 'import "./a" as a\nprint a.first(1)\n', "E_IMPORT_CYCLE"),
        ("missing", 'import "./missing-file" as m\nprint m.adjust(1)\n', "E_IMPORT"),
        ("duplicate", LOCAL + 'import "./sub/quote.bee" as f\nprint f.quote(4)\n', "E_NAME"),
        ("binding", LOCAL + "let f = 1\n", "E_NAME"),
        ("parameter", LOCAL + "fn value(f: Int) -> Int = f\n", "E_NAME"),
        ("inline", LOCAL + "print (let f = 5 in f.adjust(2))\n", "E_TYPE"),
        ("type", LOCAL + 'print f.adjust("bad")\n', "E_TYPE"),
        ("unknown-local", LOCAL + "print f.missing(4)\n", "E_NAME"),
    ):
        reject(root, tools, name, text, code)

    for app, output, libs in (("linked.bee", "fees.comb", LIBRARIES),
                              ("nested.bee", "sub/quote.bee", ()),
                              ("nested.bee", "sub/fees.bee", ())):
        original = (root / output).read_bytes()
        for tool in tools:
            invoke(root, tool, "build", app, *EDITION, *libs, "--target", "comb", "-o", output,
                   error="E_OUTPUT")
            require((root / output).read_bytes() == original, f"overwrote input {output}")

    shutil.rmtree(root)
    for hive, expected in (linked, local, nested, mixed, diamond):
        pin = sha256(hive.read_bytes()).hexdigest()
        for tool in tools:
            invoke(work, tool, "run", "--expect-sha256", pin, hive, stdout=expected)
    print("Matching v3 linked and v2 local builds, rejection controls and isolated Hive runs passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--bee", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bee-modules-") as work:
        verify(args.engine.resolve(strict=True), args.bee.resolve(strict=True), Path(work))


if __name__ == "__main__":
    main()
