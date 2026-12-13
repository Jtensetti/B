"""Compare Crownboard binaries on generated documents and invalid wire inputs."""
import argparse
import hashlib
import html
import json
from operator import itemgetter
from pathlib import Path
import subprocess
import sys


def track(*keys):
    select = itemgetter(*keys)
    return lambda run: select(run["tracks"][-1])


def cases(n):
    """Each case specifies its own expected projection of the drawing commands."""
    px = 31 + 7 * n
    yield ("grid", f'<main style="display:grid;grid-template-columns:{px}px {n}fr 1fr">'
           '<b>A</b><i>B</i><em>C</em><u>D</u></main>', "text",
           track("row", "column", "pixels", "beforePixels", "weight", "offset"),
           [(0, 0, px, 0, 0, 0), (0, 1, 0, px, n, 0),
            (0, 2, 0, px, 1, n), (1, 0, px, 0, 0, 0)])

    yield ("flex", f'<div style="display:flex"><span style="flex:{n}">A</span>'
           f'<span hidden>hidden</span><b style="flex-grow:{17-n}">B</b></div>', "text",
           track("column", "weight", "offset", "units"), [(0, n, 0, 17), (1, 17-n, n, 17)])

    yield ("nested", f'<div style="display:grid;grid-template-columns:1fr {n}fr"><b>A</b>'
           '<span style="display:flex;flex-direction:column"><i>B</i><i>C</i></span></div>',
           "text", lambda run: [(t["row"], t["weight"]) for t in run["tracks"]],
           [[(0, 1)], [(0, n), (0, 1)], [(0, n), (1, 1)]])

    color = f"#{n * 12345:06x}"
    yield ("cascade", f'<style>main > section .row{{color:{color}}} .row{{color:red}}'
           '#id{color:teal} p{color:green}</style><main><section><p class=row><b>A</b></p>'
           '<p class=row id=id>B</p><p class=row style="color:navy">C</p></section></main>',
           "text", itemgetter("color", "bold"), [(color, True), ("teal", False), ("navy", False)])

    yield ("hidden", '<style>.off {display:none}</style><div hidden><a>invisible</a></div>'
           + '<section>' * (3*n) + '<div class=off><b>skip</b></div>visible' + '</section>' * (3*n),
           "text", itemgetter("data"), ["visible"])

    kind = ("email", "search", "text", "password")[n % 4]
    yield ("form", f'<form><input type={kind} value="Å &amp; {n}"><input readonly value="no">'
           '<input disabled><input type=submit value="Ok"></form>',
           "input", itemgetter("data", "target"), [(f"Å & {n}", 2)])

    yield ("lists", f'<ol start="{n}"><li>first<li value="{2*n}">second<ul><li>X</ul></ol>',
           "item", itemgetter("data", "indent"), [(f"{n}.", 1), (f"{2*n}.", 1), ("•", 2)])

    text = ('Åäö 🐝', '日本語', 'e\u0301 שלום', '🧑\u200d💻')[(n-1) // 4] + f' <&> "{n}"\\\n'
    yield ("unicode", f'<pre><a href="/{n}"><i>{html.escape(text)}</i></a></pre>',
           "text", itemgetter("data", "href", "italic", "pre"), [(text, f"/{n}", True, True)])


def invalid(model):
    wire = json.dumps(model).encode()
    for name, data in [("empty", b""), ("truncated", wire[:-1]), ("trailing", wire+b"{}"),
                       ("comma", wire[:-1]+b",}")]:
        yield name, data, b"E_VALUE:"
    yield "missing-nodes", b"{}", b"E_TYPE:"
    yield "root-array", b"[]", b"E_TYPE:"
    # Damage the last record after a valid prefix, including nested element types.
    for group, key, wrong in [
        ("nodes", "editable", 1), ("nodes", "classes", ["ok", False]),
        ("nodes", "parent", "1"), ("nodes", "hidden", 0), ("nodes", "tag", 1),
        ("nodes", "path", [1, 2.5]), ("nodes", "children", [None]),
        ("atoms", "node", True), ("atoms", "kind", None), ("atoms", "data", {}),
    ]:
        bad = json.loads(wire)
        bad[group][-1][key] = wrong
        yield f"{group}.{key}", json.dumps(bad).encode(), b"E_TYPE:"


def compare(name, data, engines, error=None):
    reference = None
    for engine in engines:
        try:
            p = subprocess.run([engine], input=data, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired:
            sys.exit(f"{name}: {engine} timed out")
        if error is not None:
            if p.returncode != 1 or p.stdout or not p.stderr.startswith(error):
                sys.exit(f"{name}: {engine} expected rejection {error!r}, got {p.returncode}, {p.stderr[:120]!r}")
        elif p.returncode or p.stderr:
            sys.exit(f"{name}: {engine} exited {p.returncode}, {p.stderr[:120]!r}")
        result = (p.returncode, p.stdout, p.stderr)
        if reference is not None and result != reference:
            sys.exit(f"{name}: {engine} differs from {engines[0]} on stdout or stderr")
        reference = result
    return reference[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qh_root", type=Path)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path, nargs="+")
    args = parser.parse_args()
    engines = [path.resolve() for path in [args.old, *args.new]]
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(args.qh_root.resolve() / "host"))
    from document import Document

    def model(markup):
        doc = Document("https://example.test/")
        doc.feed(markup)
        return doc.finish()

    inputs = hashlib.sha256()
    valid = rejected = 0
    for n in range(1, 17):
        for group, markup, kind, select, expected in cases(n):
            name = f"{group}-{n}"
            data = json.dumps(model(markup), ensure_ascii=bool(n & 1), sort_keys=bool(n & 2)).encode()
            inputs.update(hashlib.sha256(data).digest())
            runs = json.loads(compare(name, data, engines))
            actual = [select(run) for run in runs if run["kind"] == kind]
            if actual != expected:
                sys.exit(f"{name}: expected {expected!r}, got {actual!r}")
            valid += 1
    for name, data, error in invalid(model('<p class="ok">valid</p>' * 40)):
        inputs.update(hashlib.sha256(data).digest())
        compare(name, data, engines, error)
        rejected += 1
    print(json.dumps(dict(valid=valid, rejected=rejected, engines=len(engines),
                          inputs_sha256=inputs.hexdigest(), byte_identical=True)))


if __name__ == "__main__":
    main()
