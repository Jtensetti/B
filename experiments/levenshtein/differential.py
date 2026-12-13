"""Check the recursive programs on independent data, without any upstream files.

Run with python3 experiments/levenshtein/differential.py /path/to/bvm.
These are semantic checks. They don't infer which execution path was selected.
"""
import argparse
from bisect import bisect_left
import json
from pathlib import Path
import random
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
REPEATS = 3


def edit(a, b, delete=1, substitute=1):
    """Full matrix with independent row storage and unit insertion cost."""
    grid = [[i * delete] + [0] * len(b) for i in range(len(a) + 1)]
    grid[0] = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        for j, y in enumerate(b, 1):
            grid[i][j] = min(grid[i][j - 1] + 1, grid[i - 1][j] + delete,
                             grid[i - 1][j - 1] + (x != y) * substitute)
    return grid[-1][-1]


def lcs(a, b):
    """Longest common subsequence by increasing positions, independent of Bee's DP."""
    tails = []
    for x in a:
        for j in reversed(range(len(b))):
            if x == b[j]:
                k = bisect_left(tails, j)
                tails[k:k + 1] = [j]
    return len(tails)


def suffix_alignment(a, b):
    """Best alignment ending at both final symbols, including the empty suffix.

    Bee resets negative local scores to zero and reads just the final cell.
    Here we score global alignments of all reversed prefixes without any resets.
    """
    best = 0
    row = [-2 * j for j in range(len(b) + 1)]
    for i, x in enumerate(reversed(a), 1):
        current = [-2 * i]
        for j, y in enumerate(reversed(b), 1):
            current.append(max(row[j - 1] + (2 if x == y else -1), row[j] - 2, current[-1] - 2))
        best = max(best, max(current))
        row = current
    return best


def datasets(seed):
    rng = random.Random(seed)
    yield b""
    yield b"\n\n"
    yield b"kitten\nsitting\nAA\nAA\n\n\x00\xff\r\nABCDX\nABCDY\nXXabcd\nYYabcd\n"
    yield b"\n".join(bytes(rng.choices(b"abc\x00\x80\xff", k=rng.randrange(24))) for _ in range(129))
    # Distinct distances for equally sized pairs, including partially filled batches.
    for pairs in (15, 16, 17, 31, 32, 33, 64):
        yield b"\n".join(bytes(rng.choices(b"ab\x00\x80\xff", k=8)) for _ in range(pairs + 1))
    # Probe integer boundaries in both dimensions, including exactly 255 and 256 edits.
    yield b"\n".join(word for n in (7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 255, 256, 257)
                    for word in (b"ax", b"a" * n, b"xa"))


def change(source, edits):
    for old, new in edits.items():
        if source.count(old) != 1:
            raise ValueError(f"expected one occurrence of {old!r}")
        source = source.replace(old, new)
    return source


def variants(source):
    yield "original", source, edit
    renamed = (source.replace("next_cells", "build_tail").replace("next_rows", "advance")
               .replace("edit_distance", "score").replace("one_pass", "aggregate"))
    yield "renamed", renamed, edit
    yield "expensive-mismatch", change(renamed, {"then 0 else 1": "then 0 else 3"}), (
        lambda a, b: edit(a, b, substitute=3)
    )
    for cost in (2, 2**64 + 1):
        weighted = change(renamed, {
            "then 0 else 1": f"then 0 else {cost}",
            "(previous[column] ?? 0) + 1": f"(previous[column] ?? 0) + {cost}",
            "[row_index]": f"[row_index * {cost}]",
            "right_word, 1, row_index)": f"right_word, 1, row_index * {cost})",
            "then tally(source)": f"then tally(source) * {cost}",
        })
        yield f"weighted-{cost}", weighted, lambda a, b, c=cost: edit(a, b, c, c)
    zero_edges = change(renamed, {
        "[row_index]": "[0]",
        "right_word, 1, row_index)": "right_word, 1, 0)",
        "then tally(source)": "then 0",
        "then tally(target)": "then 0",
        "steps(tally(target) + 1)": "[0 for k in steps(tally(target) + 1)]",
    })
    cell = "pick_low((previous[column] ?? 0) + 1, pick_low(left + 1, substitution))"
    yield "lcs", change(zero_edges, {
        "then 0 else 1": "then 1 else 0",
        cell: "pick_high(previous[column] ?? 0, pick_high(left, substitution))",
    }), lcs
    yield "suffix-alignment", change(zero_edges, {
        "then 0 else 1": "then 2 else -1",
        cell: "pick_high(0, pick_high((previous[column] ?? 0) - 2, pick_high(left - 2, substitution)))",
    }), suffix_alignment


def build(bvm, directory, name, source):
    src = directory / (name + ".bee")
    src.write_text(source, encoding="utf-8")
    app = directory / name
    subprocess.run([bvm, "build", src, "--edition", "0.39-preview", "--target", "native", "-o", app],
                   check=True, stdout=subprocess.DEVNULL, timeout=60)
    return app


def check_output(app, raw, words, oracle):
    expected = [oracle(a, b) for a, b in zip(words, words[1:])]
    total = REPEATS * (oracle([], words[0]) + sum(expected))
    result = subprocess.run([app], input=raw, capture_output=True, timeout=30)
    if result.returncode or result.stderr:
        raise AssertionError((app.name, result.returncode, result.stderr))
    vector, checksum = map(json.loads, result.stdout.splitlines())
    if (not all(type(x) is int for x in vector) or type(checksum) is not int
            or (vector, checksum) != (expected, total)):
        raise AssertionError((app.name, raw, vector, checksum, expected, total))


def check_failure(app, raw, error):
    result = subprocess.run([app], input=raw, capture_output=True, timeout=30)
    if result.returncode != 1 or result.stdout or error.encode() not in result.stderr:
        raise AssertionError(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bvm", type=Path)
    parser.add_argument("--seed", type=int, default=61439)
    args = parser.parse_args()
    bvm = args.bvm.resolve()
    bench = (HERE / "bench-10000.bee").read_text(encoding="utf-8")
    vector = (HERE / "check.bee").read_text(encoding="utf-8").splitlines()[-1]
    source = change(bench, {"let repetitions = 10000": f"{vector}\nlet repetitions = {REPEATS}"})
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for name, program, oracle in variants(source):
            app = build(bvm, directory, name, program)
            pairs = 0
            for raw in datasets(args.seed):
                words = raw.split(b"\n")
                check_output(app, raw, words, oracle)
                pairs += len(words) - 1
            print(f"{name} passed {pairs} adjacent pairs and all {REPEATS}-pass totals")

        # Values with identical low bits must stay distinguishable outside the byte domain.
        signed = (source.split("let raw_input:")[0] + "let words: List[List[Int]] = read_json(next_line())\n"
                  + source[source.index(vector):])
        app = build(bvm, directory, "signed", signed)
        words = [[-1, 0, 1], [255, 256, 257], [2**64 + 255, 256, 257], [-2**63, 0, 0], [0, 0, 0]]
        check_output(app, json.dumps(words).encode() + b"\n", words, edit)
        check_failure(app, b"[[0,1],[1,false]]\n", "E_TYPE: expected Int")

        for signature, contract, failure in (
            ("List[Int] pure =", "requires column <= 2", "Precondition of next_cells failed"),
            ("previous_row: List[Int]) -> Int pure =", "ensures result == 0", "Postcondition of next_rows failed"),
        ):
            guarded = change(bench, {signature: signature[:-1] + contract + " =",
                                     "let repetitions = 10000": "let repetitions = 1"})
            app = build(bvm, directory, failure.split()[0], guarded)
            check_failure(app, b"aa\nbbb", f"E_CONTRACT: {failure}")
        print(f"Signed symbols, malformed input and both contract failures passed (seed {args.seed})")


if __name__ == "__main__":
    main()
