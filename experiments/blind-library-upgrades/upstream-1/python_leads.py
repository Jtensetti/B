"""Find old documented Python calls for custodian review. Never import or execute a provider."""

import argparse
import ast
import collections
import doctest
import hashlib
import json
from pathlib import Path, PurePosixPath
import tarfile
import warnings

from acquire_baselines import read_frame


def dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else ""
    return ""


def literal(node, bindings):
    if isinstance(node, ast.Name) and node.id in bindings:
        return bindings[node.id]
    obj = ast.literal_eval(node)
    # The fixture format uses JSON with finite numbers and text keys.
    encoded = json.dumps(obj, allow_nan=False)
    decoded = json.loads(encoded)
    if obj != decoded or isinstance(obj, tuple):
        raise ValueError("not a JSON literal")
    return obj


def parametrize(function):
    decorators = [d for d in function.decorator_list if isinstance(d, ast.Call)
                  and dotted(d.func).endswith(".mark.parametrize")]
    if not decorators:
        return [{}]
    if len(decorators) != 1 or len(decorators[0].args) < 2:
        return [{}]
    try:
        labels = ast.literal_eval(decorators[0].args[0])
        names = [name.strip() for name in labels.split(",")] if isinstance(labels, str) else list(labels)
        if not names or not all(isinstance(s, str) and s.isidentifier() for s in names):
            return [{}]
        rows = []
        for example in decorators[0].args[1].elts:
            nodes = [example] if len(names) == 1 else example.elts
            if len(nodes) == len(names):
                rows.append(dict(zip(names, (literal(node, {}) for node in nodes))))
        return rows or [{}]
    except (AttributeError, ValueError, TypeError, SyntaxError):
        return [{}]


def add_pair(hits, path, lineno, term, expected, bindings, origin):
    if not isinstance(term, ast.Call) or term.keywords:
        return
    operation = dotted(term.func)
    if not operation:
        return
    try:
        args = [literal(n, bindings) for n in term.args]
        value = literal(expected, bindings)
    except (ValueError, TypeError, OverflowError, SyntaxError, RecursionError):
        return
    hits.append({"path": path, "line": lineno, "reference": operation,
                 "args": args, "expected": value, "origin": origin})


def old_calls(node, path, hits, bindings):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        for env in parametrize(node):
            for statement in node.body:
                old_calls(statement, path, hits, env)
        return
    pairs = []
    if isinstance(node, ast.Assert) and isinstance(node.test, ast.Compare):
        test = node.test
        if len(test.ops) == 1 and isinstance(test.ops[0], (ast.Eq, ast.Is)):
            pairs = [(test.left, test.comparators[0]), (test.comparators[0], test.left)]
    if isinstance(node, ast.Call) and len(node.args) >= 2:
        method = dotted(node.func).split(".")[-1]
        if method in {"assertEqual", "assertEquals", "assertListEqual", "assertDictEqual"}:
            pairs = [(node.args[0], node.args[1]), (node.args[1], node.args[0])]
    for term, expected in pairs:
        add_pair(hits, path, node.lineno, term, expected, bindings, "assertion")
    for child in ast.iter_child_nodes(node):
        old_calls(child, path, hits, bindings)


def documented(text, path, first_line, hits):
    if ">>>" not in text:
        return
    try:
        examples = doctest.DocTestParser().get_examples(text)
    except ValueError:
        return
    for ex in examples:
        try:
            term = ast.parse(ex.source, mode="eval").body
            expected = ast.parse(ex.want.strip(), mode="eval").body
        except (ValueError, SyntaxError, RecursionError):
            continue
        add_pair(hits, path, first_line + ex.lineno, term, expected, {}, "doctest")


def inspect(path):
    hits = []
    definitions = collections.defaultdict(list)
    skipped = collections.Counter()
    with tarfile.open(path) as source:
        for member in source:
            name = PurePosixPath(member.name)
            suffix = name.suffix.lower()
            if not member.isfile() or suffix not in {".py", ".md", ".rst", ".txt"}:
                continue
            if member.size > 2_500_000:
                skipped["large text file"] += 1
                continue
            data = source.extractfile(member).read()
            text = data.decode("utf-8", errors="replace")
            if suffix != ".py":
                documented(text, member.name, 1, hits)
                continue
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    tree = ast.parse(text)
            except (ValueError, SyntaxError, RecursionError):
                skipped["could not parse as current Python"] += 1
                continue
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                    definitions[node.name].append({"path": member.name, "line": node.lineno,
                                                   "sha256": hashlib.sha256(data).hexdigest()})
            old_calls(tree, member.name, hits, {})
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    value = ast.get_docstring(node, clean=False)
                    if value:
                        documented(value, member.name, node.body[0].lineno, hits)
    leads = []
    for hit in hits:
        matches = definitions.get(hit["reference"].split(".")[-1], ())
        if matches:
            leads.append({**hit, "same_name_definitions": matches})
    return {"possible_source_calls": leads, "uninspected": dict(skipped)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--rank", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True, help="private custodian destination")
    args = parser.parse_args()
    records = read_frame(args.frame)
    if not 1 <= args.rank <= len(records):
        parser.error("Rank outside the committed frame")
    record = records[args.rank - 1]
    archive = args.cache / record["sha256"]
    if hashlib.sha256(archive.read_bytes()).hexdigest() != record["sha256"]:
        parser.error("Archive differs from the original old release")
    report = {"rank": args.rank, "old_sha256": record["sha256"], **inspect(archive),
              "status": "leads only; verify original binding, all old contracts and project eligibility"}
    with args.out.open("x", encoding="utf-8") as dest:
        json.dump(report, dest, ensure_ascii=False, indent=2, allow_nan=False)
        dest.write("\n")


if __name__ == "__main__":
    main()
