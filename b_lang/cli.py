"""Command line interface for B source and sealed programs."""
from __future__ import annotations

import argparse
import os
import json
import sys
from pathlib import Path

from . import __version__, editions, native, clarify_cli, comment_migration, handoff_cli, register_view
from .types import BError


SPEC_VERSION = editions.DEFAULT_EDITION
SOURCE_SUFFIXES = (".bee", ".b4", ".bsrc", ".b")
BUNDLE_TARGETS = ("hive", "bpack")



def read_source(path: Path, *, newline: str | None = None) -> str:
    if path.suffix.lower() not in SOURCE_SUFFIXES:
        raise BError("E_EXTENSION", "Expected .bee, .b4, .bsrc or legacy .b source file")
    with path.open(encoding="utf-8", newline=newline) as stream:
        return stream.read()


def compile_file(path: Path, *, conditional_guarantees: bool = True, delta_path: Path | None = None):
    from .compiler import compile_b

    source = read_source(path)
    if delta_path is not None:
        from .revisions import attach_delta
        source = attach_delta(source, read_source(delta_path))
    return compile_b(source, conditional_guarantees=conditional_guarantees, base_dir=path.resolve().parent)


def show_revision(args) -> int:
    from .revisions import check_revision
    try:
        delta = read_source(args.delta) if args.delta else None
        report = check_revision(read_source(args.before), read_source(args.after), delta=delta)
    except (BError, OSError, UnicodeError) as exc:
        report = {"status": "invalid", "reason": str(exc)}
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f"{report['status']}: {report.get('reason') or report.get('method', '')}")
        if report['status'] == 'counterexample' and 'function' in report:
            args_text = json.dumps(report.get('arguments'), ensure_ascii=False)
            print(f"{report['function']} {args_text}: expected {report.get('expected')!r}, "
                  f"got {report.get('actual')!r}")
        elif 'output_index' in report:
            print(f"print {report['output_index']}: expected {report['expected']!r}, "
                  f"got {report['actual']!r}")
    return int(report["status"] != "proved")


def show_impact(args) -> int:
    from .impact import compare

    revisions = []
    for revision, path in (("before", args.before), ("after", args.after)):
        try:
            revisions.append(compile_file(path).analysis)
        except (BError, OSError, ValueError, RuntimeError) as exc:
            error = {"code": getattr(exc, "code", "E_INPUT"), "message": str(exc)}
            if args.json:
                print(json.dumps({"status": "rejected", "revision": revision, "error": error}))
            else:
                print(f"B impact ({revision}, {path}): {exc}", file=sys.stderr)
            return 1
    report = compare(*revisions)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for row in report["changes"]:
            old, new = row["before"], row["after"]
            item = new or old
            location = f"{old['site']} -> {new['site']}" if row["moved"] else item["site"]
            condition = item["requirement"]
            if old and new and old["requirement"] != new["requirement"]:
                condition = f"{old['requirement']} -> {new['requirement']}"
            print(f"{row['change']} {item['caller']} [{location}] {condition}: "
                  f"{old['status'] if old else '-'} -> {new['status'] if new else '-'}")
        print(f"{len(report['changes'])} changed obligation(s), {report['unchanged']} unchanged")
    return 0


def terminal_note(command: str, *, structured: bool = False, done: bool = False) -> None:
    """Decorate only an interactive chat with Bee, never the program stream."""
    labels = {"run": "Running", "check": "Checking", "build": "Building",
              "seal": "Sealing", "upgrade": "Upgrading"}
    if done:
        labels = {"build": "Build complete", "seal": "Package sealed"}
    if (command not in labels or structured or "NO_EMOJI" in os.environ
            or "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb"
            or not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))):
        return
    mark = "🍯" if done else "🐝"
    note = f"{mark} Bee · {labels[command]}"
    try:
        # Keep legacy terminal encodings usable; ASCII output is the default.
        note.encode(sys.stderr.encoding or "ascii")
    except (UnicodeError, LookupError):
        return
    print(note, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    status = _dispatch(argv)
    if status == 0 and argv:
        terminal_note(argv[0], structured="--json" in argv, done=True)
    return status


def _dispatch(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="b", description="Bee programming language")
    parser.add_argument("--version", action="version", version=f"B tools {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("editions", help="List the bundled source rule editions")
    for cmd in ("check", "run", "build"):
        p = sub.add_parser(cmd)
        p.add_argument("file", type=Path, help="B source file (.bee, .b4, .bsrc or .b)")
        p.add_argument("--strict", action="store_true", help="Reject unresolved static checks")
        p.add_argument("--with", dest="delta", type=Path, metavar="DELTA.bee",
                       help="Compile with a file of executable also declarations")
        if cmd in ("check", "build"):
            p.add_argument("--native-provider", action="append", default=[], metavar="ALIAS=MANIFEST",
                           help="Use a typed native library directly, without a separate language process")
            p.add_argument("--native-examples", type=Path, metavar="EXAMPLES.bee",
                           help="Explicitly execute native library examples before accepting or sealing a candidate")
            p.add_argument("--native-example-jobs", type=int, choices=range(1, 9), metavar="N",
                           help="Run independent native examples in up to N concurrent processes (default: 1)")
            p.add_argument("--native-baseline", type=Path, metavar="OLD_DELIVERY",
                           help="Test a replacement against sealed examples from the old Hive, executable, or recovered native snapshot")
            p.add_argument("--native-baseline-sha256", metavar="HEX",
                           help="Use the old native delivery only if its exact bytes match this SHA-256")
        if cmd == "check":
            p.add_argument("--joint", action="append", default=[], type=Path, metavar="REQUEST",
                           help="Check a relation on pairs of native calls in an explicit grid (repeatable)")
            p.add_argument("--no-conditional-guarantees", action="store_true",
                           help="Run the same checker with conditional result guarantees disabled")
            p.add_argument("--explain", action="store_true",
                           help="Explain open divisor and integer argument checks")
            p.add_argument("--require-proofs", action="store_true", help="Reject any reported contract or divisor obligation without a static proof")
            p.add_argument("--lock", type=Path, metavar="LOCK.json",
                           help="Verify signatures, semantic facets and behavioral probes against a dependency lockfile before execution")
            p.add_argument("--json", action="store_true", help="Machine-readable diagnostics and foreign assumptions")
            p.add_argument("--library-examples", action="store_true",
                           help="Run each example of an imported function on its own and report it")
        elif cmd == "build":
            p.add_argument("--target", choices=("py", "js", "js-exact", "comb", "bir", "native", "web", *BUNDLE_TARGETS), default="py",
                           help="Build Python, JavaScript (js-exact uses BigInt in 0.39-preview), Web (HTML+CSS+JS), portable Comb, a standalone executable, or a sealed .hive (or .bpack)")
            p.add_argument("-o", "--output", "--out", dest="output", type=Path, help="Output file")
            p.add_argument("--node-only", action="store_true",
                           help="Preview: seal a strictly checked npm-only program with Node and no Python runtime")
            go = p.add_mutually_exclusive_group()
            go.add_argument("--go-native", action="store_true",
                            help="Seal a strict Go-only Preview Hive without a Python runtime (Linux or macOS)")
            go.add_argument("--go-linked", action="store_true",
                            help="Link selected Go calls directly into the Preview Hive runner (Linux or macOS)")
            p.add_argument("--workflow-cases", type=Path, metavar="CASES.json",
                           help="Check complete Preview output before publishing a Hive")
            p.add_argument("--workflow-baseline", type=Path, nargs=2, metavar=("OLD.hive", "RECEIPT.json"),
                           help="Check both the approved release and its replacement before creating a new Hive")
            p.add_argument("--print-workflow-receipt", action="store_true",
                           help="Print an unsigned JSON receipt after a regular Hive passes the sealed workflow check")
            p.add_argument("--self-contained", action="store_true", help="Produce one native executable from a Hive build without a hosted runtime")
            p.add_argument("--include-python", action="append", default=[], metavar="MODULE",
                           help="Include a dynamically imported Python module in a Hive (repeatable)")
            p.add_argument("--include-npm", action="append", default=[], metavar="PACKAGE",
                           help="Include a dynamically loaded npm package in a Hive (repeatable)")
            p.add_argument("--storage", choices=("compact", "fast-start", "zstd", "zstd-small-window"),
                           help="Hive storage profile (default: fast-start, which stores large native binaries uncompressed; compact uses DEFLATE; zstd uses Python 3.14+; zstd-small-window trades sealing time for lower decoder memory)")
            p.add_argument("--jvm-runtime", type=Path, help="Pin this Linux JRE for JVM providers in Hive")
            p.add_argument("--requires", action="append", default=[], metavar="REQUIREMENT",
                           help="Record an external service or hardware requirement in a Hive (repeatable)")
        elif cmd == "run":
            p.add_argument("--backend", choices=("py", "js", "native"), default="py", help="Execution backend")
    bind_c = sub.add_parser("bind-c", help="Generate a typed package for a compiled C library")
    bind_c.add_argument("manifest", type=Path)
    bind_c.add_argument("-o", "--output", type=Path, required=True, help="New Python package directory")
    bind_jvm = sub.add_parser("bind-jvm", help="Generate a typed package for Java static methods")
    bind_jvm.add_argument("manifest", type=Path)
    bind_jvm.add_argument("-o", "--output", type=Path, required=True, help="New Python provider package")
    bind_jvm.add_argument("--verify", action="store_true",
                          help="Resolve declared signatures in the copied JARs before publishing the provider")
    qualify_cmd = sub.add_parser("qualify", help="Record trusted calls to dependencies before an upgrade")
    qualify_cmd.add_argument("file", type=Path)
    qualify_cmd.add_argument("--cases", type=Path, required=True, help="JSON inputs by fully qualified dependency operation")
    qualify_cmd.add_argument("-o", "--output", type=Path, help="Default: FILE.api-lock.json, verified on check, build and run")
    verify_cmd = sub.add_parser("verify-api", help="Replay locked calls without executing the application")
    verify_cmd.add_argument("file", type=Path)
    verify_cmd.add_argument("--lock", type=Path)
    verify_cmd.add_argument("--require-examples", action="store_true",
                            help="Fail if any statically identified dependency operation lacks an example")
    lock_cmd = sub.add_parser("lock", help="Create or verify a behavioral dependency lockfile")
    lock_cmd.add_argument("file", type=Path, help="B source file")
    lock_cmd.add_argument("--out", type=Path, metavar="LOCK.json", help="Lockfile path (default: FILE.lock.json)")
    lock_cmd.add_argument("--verify", action="store_true", help="Verify against an existing lockfile instead of writing one")
    lock_cmd.add_argument("--strict", action="store_true", help="Reject unresolved static warnings")
    lock_cmd.add_argument("--json", action="store_true", help="Machine-readable report")
    ir_command = sub.add_parser("comb", aliases=["ir"], help="Emit the checked, backend-neutral Comb as JSON")
    ir_command.add_argument("file", type=Path)
    ir_command.add_argument("--strict", action="store_true")
    ir_command.add_argument("--optimized", action="store_true", help="Show BIR after the safe optimization pass")
    audit_command = sub.add_parser("audit", help="Measure direct Python signatures visible to B; does not import target")
    audit_command.add_argument("target", help="py:module.name")
    audit_command.add_argument("--json", action="store_true")
    inspect = sub.add_parser('inspect', help='Inspect Python, Node.js, .NET, Go or Rust function signatures')
    inspect.add_argument('target', help='py:module, js:package, net:Type, go:pkg, rs:mod, '
                                       'or go:./project, rust:./project, cs:./project')
    inspect.add_argument('--symbol', metavar='NAME', help='Only show signatures for this exact public name')
    inspect.add_argument('--json', action='store_true', help='Machine-readable result')
    inspect.add_argument('--live', action='store_true', help='Read live host metadata instead of the checked-in snapshot')
    inspect.add_argument('--verify', action='store_true', help='Fail if the live host metadata differs from the snapshot')
    adopt_audit = sub.add_parser("adopt-audit", help="List Python leaf functions B can compile as checked native functions")
    adopt_audit.add_argument("target", help="py:module.name")
    adopt_audit.add_argument("--json", action="store_true")
    discover = sub.add_parser("discover", help="Propose and check an integer result contract from the current implementation")
    discover.add_argument("file", type=Path)
    discover.add_argument("--function", required=True, help="Name of the native B function")
    discover.add_argument("--expect", help="Require proof of an independent affine equality, e.g. 'result == free + booked'")
    discover.add_argument("--trace", action="store_true", help="Include the observations and eliminated candidates")
    discover.add_argument("--json", action="store_true", help="Emit a machine-readable report")
    register_view.add_command(sub)
    handoff_cli.add_command(sub)
    comment_migration.add_command(sub)
    clarify_cli.add_command(sub)
    impact = sub.add_parser("impact", help="Compare contract obligations in two revisions")
    impact.add_argument("before", type=Path)
    impact.add_argument("after", type=Path)
    impact.add_argument("--json", action="store_true")
    revision = sub.add_parser("revision", help="Check a candidate against the accepted program plus its declared change")
    revision.add_argument("before", type=Path)
    revision.add_argument("after", type=Path)
    revision.add_argument("--delta", type=Path, help="Pin the authorized change from a separate .bee file")
    revision.add_argument("--json", action="store_true")
    ask_command = sub.add_parser("ask", help="Find the input an also declaration leaves ambiguous and ask one question")
    ask_command.add_argument("file", type=Path)
    ask_command.add_argument("--with", dest="delta", type=Path, metavar="DELTA.bee",
                             help="Examine the also declarations in a separate file")
    ask_command.add_argument("--answer", metavar="VALUE", help="Answer the open question with one of the offered values")
    ask_command.add_argument("--apply", action="store_true", help="Write the answered revision back to the files")
    ask_command.add_argument("--json", action="store_true")
    seal_cmd = sub.add_parser("seal", help="Seal a B program and its checked dependencies into an immortal offline capsule")
    seal_cmd.add_argument("file", type=Path, help="B source file")
    seal_cmd.add_argument("-o", "--output", type=Path, help="Capsule output path (default: FILE.bcapsule.json)")
    seal_cmd.add_argument("--native", type=Path, help="Also pack a standalone offline native executable")
    seal_cmd.add_argument("--library", action="append", default=[], help="Attach BIR library (ALIAS=PATH)")
    seal_cmd.add_argument("--adapter", action="append", default=[], help="Attach pure B compatibility adapter (ALIAS=SHIM.bee)")
    seal_cmd.add_argument("--json", action="store_true")
    upgrade_cmd = sub.add_parser("upgrade", help="Atomically upgrade a sealed capsule to a new library (with optional adapter)")
    upgrade_cmd.add_argument("capsule", type=Path, help="Existing .cell.json or .bcapsule.json file")
    upgrade_cmd.add_argument("--library", required=True, help="Candidate BIR library (ALIAS=NEW.bir)")
    upgrade_cmd.add_argument("--adapter", type=Path, help="Optional pure B compatibility adapter (.bee) wrapping upstream")
    upgrade_cmd.add_argument("--native", type=Path, help="Also atomically update standalone native executable")
    upgrade_cmd.add_argument("--json", action="store_true")
    source_commands = ("check", "run", "build", "ir", "lock", "ask", "next", "view", "discover",
                       "revision", "impact", "clarify", "migrate-comments")
    for command in (*source_commands, "qualify", "verify-api", "seal"):
        sub.choices[command].add_argument("--edition", help="Source rule edition (also configurable in b.toml)")
    args = parser.parse_args(argv)
    terminal_note(args.command, structured=getattr(args, "json", False))
    if args.command == "comb":
        args.command = "ir"
    if args.command == "build" and args.target == "comb":
        args.target = "bir"
    if args.command == "build" and (args.go_native or args.go_linked):
        go_flag = "--go-linked" if args.go_linked else "--go-native"
        if args.target != "hive" or args.node_only or args.native_provider or args.self_contained:
            parser.error(f"{go_flag} requires --target hive without another runner or provider")
        if args.delta or args.include_python or args.include_npm or args.jvm_runtime or args.requires:
            parser.error(f"{go_flag} cannot use --with or hosted dependency overrides")
    if getattr(args, "self_contained", False):
        if args.target != "hive":
            parser.error("--self-contained requires --target hive")
        storage_override = args.storage is not None and not (args.native_provider and args.storage in ("fast-start", "compact"))
        if args.node_only or args.include_python or args.include_npm or args.jvm_runtime or args.requires or storage_override:
            parser.error("--self-contained cannot use hosted dependencies, external requirements or storage overrides")
    if getattr(args, "native_examples", None) is not None and not args.native_provider:
        parser.error("--native-examples requires --native-provider")
    baseline = getattr(args, "native_baseline", None)
    baseline_digest = getattr(args, "native_baseline_sha256", None)
    if baseline_digest is not None and baseline is None:
        parser.error("--native-baseline-sha256 requires --native-baseline")
    if baseline is not None:
        if not args.native_provider:
            parser.error("--native-baseline requires --native-provider")
        if args.command == "build" and args.output is None:
            parser.error("--native-baseline requires an explicit new output (-o) for a build")
        if args.native_examples is not None:
            parser.error("--native-baseline uses the sealed examples; do not supply --native-examples")
    jobs = getattr(args, "native_example_jobs", None)
    if jobs is not None and not (args.native_provider and (args.native_examples is not None or baseline is not None)):
        parser.error("--native-example-jobs requires --native-examples or --native-baseline with a native provider")
    if args.command == "build" and args.workflow_baseline and (args.workflow_cases is None or args.node_only):
        parser.error("--workflow-baseline requires --workflow-cases on a regular Hive")
    if args.command == "build" and args.print_workflow_receipt and (args.workflow_cases is None or args.node_only):
        parser.error("--print-workflow-receipt requires --workflow-cases on a regular Hive")
    if args.command == "build" and args.workflow_cases is not None and not args.node_only:
        if args.target != "hive" or args.self_contained or args.native_provider or args.delta:
            parser.error("--workflow-cases requires a regular --target hive build")
    if args.command == "build" and args.node_only:
        if (args.target != "hive" or args.delta or args.native_provider or args.include_python
                or args.include_npm or args.requires or args.jvm_runtime):
            parser.error("--node-only requires --target hive without provider, delta or dependency overrides")
        from .bpack_node_only import build
        try:
            output = args.output or args.file.with_suffix(".hive")
            build(args.file, output, args.edition, storage=args.storage or "fast-start",
                  workflow_cases=args.workflow_cases)
        except (BError, OSError, ValueError, RuntimeError) as exc:
            print(f"Bee build: {exc}", file=sys.stderr)
            return 1
        print(f"Sealed {args.file} -> {output} (Node-only preview)")
        return 0
    if getattr(args, "native_provider", None):
        if args.strict:
            parser.error("E_STRICT_UNSUPPORTED: --strict cannot be used with --native-provider; "
                         "the native compiler checks types but does not check unresolved assertions or contracts")
        output = None
        if args.edition not in (None, "0.38", "0.38.0", "0.39-preview") or args.delta:
            parser.error("native providers require Bee 0.38 or 0.39-preview without --with")
        if args.command == "build":
            if args.jvm_runtime is not None:
                parser.error("--jvm-runtime cannot be used with --native-provider")
            if args.target != "hive" or args.include_python or args.include_npm or args.requires:
                parser.error("--native-provider builds require --target hive, without hosted library or external-service overrides")
            if args.storage not in (None, "fast-start", "compact"):
                parser.error("--native-provider storage must be fast-start or compact")
            output = args.output or args.file.with_suffix("" if args.self_contained else ".hive")
        elif any((args.json, args.joint, args.explain, args.lock, args.require_proofs,
                  args.no_conditional_guarantees, args.library_examples)):
            parser.error("native provider checks do not yet support hosted reports, proofs or locks")
        try:
            status = native.provider_command(args.file, args.native_provider, output=output,
                                             self_contained=getattr(args, "self_contained", False),
                                             examples=args.native_examples, baseline=baseline, baseline_digest=baseline_digest,
                                             example_jobs=jobs, edition=args.edition,
                                             storage=getattr(args, "storage", None))
        except (BError, OSError) as exc:
            print(f"Bee {args.command}: {exc}", file=sys.stderr)
            return 1
        if not status:
            if output:
                print(f"Sealed {args.file} -> {output}")
            elif baseline is not None:
                print(f"Checked {args.file} against sealed native examples; no Hive written")
            else:
                print(f"Checked {args.file}")
        return status
    if args.command in {"bind-c", "bind-jvm"}:
        if args.command == "bind-c":
            from .cabi import generate
        else:
            from .jvm import generate
        try:
            if args.command == "bind-jvm":
                generate(args.manifest, args.output, verify=args.verify)
            else:
                generate(args.manifest, args.output)
        except (BError, OSError, ValueError) as exc:
            print(f"Bee {args.command}: {exc}", file=sys.stderr)
            return 1
        print(f"Created {args.output}")
        return 0
    if args.command == "editions":
        print("\n".join(editions.catalog()))
        return 0
    if args.command == "seal":
        from .immortal import seal_program
        try:
            def _parse_kv(items):
                out = {}
                for item in items:
                    if "=" not in item:
                        raise BError("E_USAGE", f"Expected ALIAS=PATH, got {item!r}")
                    k, v = item.split("=", 1)
                    out[k] = Path(v)
                return out
            suffix = ".cell.json" if editions.select(args.file, args.edition) == "0.38" else ".bcapsule.json"
            out_path = args.output or args.file.with_suffix(args.file.suffix + suffix)
            report = seal_program(
                args.file,
                out_path,
                edition=args.edition,
                native_out=args.native,
                extra_libraries=_parse_kv(args.library),
                extra_adapters=_parse_kv(args.adapter),
            )
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            else:
                print(f"Sealed {args.file} -> {out_path} (edition {report['edition']})")
            return 0
        except (BError, OSError, ValueError) as exc:
            print(f"B seal: {exc}", file=sys.stderr)
            return 1
    if args.command == "upgrade":
        from .immortal import upgrade_capsule
        try:
            if "=" not in args.library:
                raise BError("E_USAGE", f"Expected ALIAS=PATH, got {args.library!r}")
            alias, cand = args.library.split("=", 1)
            report = upgrade_capsule(
                args.capsule,
                alias,
                Path(cand),
                adapter_source=args.adapter,
                native_out=args.native,
            )
            if args.json:
                print(json.dumps(report, indent=2, ensure_ascii=False))
            elif report["upgraded"]:
                print(f"Upgraded {args.capsule} ({alias} -> {cand}, 0 client bytes changed)")
            else:
                print(f"B upgrade preserved {args.capsule}: {report['diagnostic']}", file=sys.stderr)
            return 0 if report["upgraded"] else 1
        except (BError, OSError, ValueError) as exc:
            print(f"B upgrade: {exc}", file=sys.stderr)
            return 1
    program = getattr(args, "file", None)
    if args.command == "run" and program.suffix.lower() in (".bpack", ".hive"):
        import subprocess
        if args.edition or args.delta or args.backend != "py" or args.strict:
            parser.error("a sealed Hive already specifies its edition, backend and compiled program")
        try:
            return subprocess.run([native.engine(), "run", str(program)]).returncode
        except (BError, OSError) as exc:
            print(f"B run: {exc}", file=sys.stderr)
            return 1
    if args.command == "run" and isinstance(program, Path) and program.name.lower().endswith((".bcapsule.json", ".cell.json")):
        from .immortal import run_capsule
        try:
            stdin_data = None if sys.stdin.isatty() else sys.stdin.read()
            rc, out, err = run_capsule(program, stdin_text=stdin_data)
            if out:
                sys.stdout.write(out)
            if err:
                sys.stderr.write(err)
            return rc
        except (BError, OSError, ValueError) as exc:
            print(f"B run: {exc}", file=sys.stderr)
            return 1
    if isinstance(program, Path):
        # As Python does for a script: modules next to the program can be imported.
        folder = str(program.resolve().parent)
        if folder not in sys.path:
            sys.path.insert(0, folder)
        os.environ["B_PROGRAM_DIR"] = folder  # local go: and rust: packages are found from here
    if args.command == "build":
        if args.target in BUNDLE_TARGETS:
            from .bpack import build
            try:
                suffix = (".exe" if os.name == "nt" else "") if args.self_contained else "." + args.target
                output = args.output or program.with_suffix(suffix)
                result = build(
                    program, output, edition=args.edition, strict=args.strict, delta=args.delta,
                    modules=args.include_python, node_modules=args.include_npm,
                    external_requirements=args.requires, jvm_runtime=args.jvm_runtime,
                    storage=args.storage or "fast-start", self_contained=args.self_contained,
                    go_native=args.go_native, go_linked=args.go_linked,
                    workflow_cases=args.workflow_cases, include_workflow_receipt=args.print_workflow_receipt,
                    workflow_baseline=args.workflow_baseline,
                )
                if args.print_workflow_receipt:
                    print(json.dumps(result["workflow_receipt"], sort_keys=True))
                else:
                    print(f"Sealed {program} -> {output}")
                return 0
            except (BError, OSError, ValueError, RuntimeError) as exc:
                print(f"B build: {exc}", file=sys.stderr)
                return 1
        if args.include_python or args.include_npm or args.requires or args.storage or args.jvm_runtime:
            parser.error("--include-python, --include-npm, --jvm-runtime, --requires and --storage are Hive build options")
    if isinstance(program, Path) and args.command in ("qualify", "verify-api", "check", "run", "build"):
        from .qualification import for_edition, sidecar, write_lock
        try:
            lock = sidecar(program)
            if args.command == "qualify":
                dest = args.output or lock
                native.output_ok(program, dest)
                native.output_ok(args.cases, dest)
                data = json.loads(args.cases.read_text(encoding="utf-8"))
                result = for_edition(program, data, args.edition)
                write_lock(dest, result)
                coverage = result["coverage"]
                print(f"Recorded {coverage['qualified']} of {coverage['used']} used dependency operations in {dest}")
                if coverage["without_examples"]:
                    print("Without examples: " + ", ".join(coverage["without_examples"]))
                return 0
            if args.command == "verify-api" or lock.is_file():
                if args.command == "verify-api" and args.lock:
                    lock = args.lock
                report = for_edition(program, json.loads(lock.read_text(encoding="utf-8")), args.edition, verify=True)
                if args.command == "verify-api":
                    if args.require_examples:
                        coverage = report.get("coverage")
                        missing = coverage.get("without_examples") if isinstance(coverage, dict) else None
                        if not isinstance(missing, list) or not all(isinstance(op, str) for op in missing):
                            raise BError("E_API_COVERAGE", "Dependency operation coverage is unavailable")
                        if missing:
                            raise BError("E_API_COVERAGE", "No locked examples for " + ", ".join(sorted(missing)))
                    print("Dependency calls verified")
                    return 0
        except (BError, OSError, ValueError, RuntimeError, AttributeError) as exc:
            print(f"B {args.command}: {exc}", file=sys.stderr)
            return 1
    if args.command in source_commands:
        try:
            source_file = getattr(args, "file", None) or getattr(args, "before", None)
            # Some edit operations can print their input guide without a source file.
            marked = editions.declared(source_file, args.edition) if source_file is not None else None
            edition = marked or editions.DEFAULT_EDITION
            if args.command in ("check", "run", "build", "ir"):
                from . import package_link
                options = package_link.configuration(source_file)
                if options:
                    if args.command == "build" and args.target in ("py", "js", "js-exact"):
                        original_flags = sys.argv[1:] if argv is None else argv
                        if any(x == "--target" or x.startswith("--target=") for x in original_flags):
                            raise BError("E_BACKEND", "Linked distribution targets are bir and native. Hosted applications use b run.")
                        args.target = "native"
                    if args.command == "run" and args.backend == "js":
                        raise BError("E_BACKEND", "The JS backend cannot load BIR libraries")
                    if args.command == "check" or (args.command == "run" and args.backend == "py"):
                        flags = ["--strict"] if args.strict else []
                        if args.delta:
                            flags.extend(["--with", str(args.delta.resolve())])
                        status = package_link.hosted(source_file, edition, options, flags, run=args.command=="run")
                        if status or args.command == "run":
                            return status
            if args.command == "build" and args.target == "js-exact":
                if edition != "0.39-preview":
                    raise BError("E_BACKEND", "js-exact requires edition 0.39-preview")
                native.output_ok(source_file, args.output)
                flags = ["--strict"] if args.strict else []
                if args.delta:
                    flags.extend(["--with", str(args.delta.resolve())])
                built = editions.invoke(source_file, edition, "js-exact", flags, capture=True)
                if built.returncode == 0:
                    if args.output is not None:
                        args.output.parent.mkdir(parents=True, exist_ok=True)
                    native.publish(built.stdout, args.output)
                return built.returncode
            frozen_build = ((args.command == "build" and args.target in ("bir", "native")) or
                            (args.command == "run" and args.backend == "native"))
            if marked is not None or frozen_build or (args.command == "ir" and options):
                return native.historical(args, source_file, edition, sys.argv[1:] if argv is None else argv)
        except (BError, OSError, ValueError) as exc:
            print(f"B {args.command}: {exc}", file=sys.stderr)
            return 1
    if args.command == "ask":
        from . import ask_cli
        return ask_cli.run(args, read_source)
    if args.command == "lock":
        from .lock import create_lock, verify_lock
        lock_path = args.out or args.file.with_suffix(args.file.suffix + ".lock.json")
        try:
            source = read_source(args.file)
            if args.verify:
                lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
                report = verify_lock(source, lock_data, source_file=args.file, strict=args.strict)
            else:
                lock_data = create_lock(source, source_file=args.file)
                lock_path.write_text(json.dumps(lock_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                report = {
                    "status": "locked",
                    "lockfile": str(lock_path),
                    "symbols": len(lock_data["symbols"]),
                    "probes": len(lock_data["probes"]),
                    "fingerprints": sum(len(v) for v in lock_data["fingerprints"].values()),
                }
            if args.json:
                print(json.dumps(report, ensure_ascii=False))
            else:
                print(f"B lock: {report['status']} ({lock_path})")
            return 0
        except (BError, OSError, ValueError, RuntimeError) as exc:
            if args.json:
                print(json.dumps({"status": "rejected", "error": {"code": getattr(exc, "code", "E_LOCK"), "message": str(exc)}}, ensure_ascii=False))
            else:
                print(f"B lock: {exc}", file=sys.stderr)
            return 1
    if args.command == "revision":
        return show_revision(args)
    if args.command == "next":
        return handoff_cli.run(args, read_source)
    if args.command == "migrate-comments":
        return comment_migration.run(args, read_source)
    if args.command == "view":
        return register_view.run(args, read_source)
    if args.command == "clarify":
        return clarify_cli.run(args, compile_file)
    if args.command == "discover":
        from .proposals import report
        try:
            data = report(compile_file(args.file).ir, args.function, expect=args.expect, trace=args.trace)
        except (BError, OSError, ValueError, RuntimeError) as exc:
            if args.json:
                print(json.dumps({"status": "rejected", "error": {"code": getattr(exc, "code", "E_INPUT"), "message": str(exc)}}))
            else:
                print(f"B discover: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(data, ensure_ascii=False))
        else:
            print(f"{data['function']}: {data['status']}. {data['reason']}")
            if data['proposed_contract']:
                print(f"{data['proposed_contract']} ({data['verification']['status']} for the current implementation)")
            if data["declared_counterexample"]:
                print("Declared postcondition counterexample:", json.dumps(data["declared_counterexample"]))
            elif data["declared_audit"] in {"unsupported", "incomplete", "unobserved"}:
                print("Declared postcondition audit:", data["declared_audit"])
            if "expectation" in data:
                print("Supplied expectation:", json.dumps(data["expectation"]))
            if args.trace:
                print(json.dumps(data["trace"], indent=2))
        return int(args.expect is not None and data["expectation"]["status"] != "proved")
    if args.command == "impact":
        return show_impact(args)
    if args.command == "adopt-audit":
        from .adoption import audit_adoptable
        try:
            if not args.target.startswith("py:"):
                raise BError("E_ADOPT", "Expected py:module.name")
            report = audit_adoptable(args.target[3:])
            if args.json:
                print(json.dumps(report, ensure_ascii=False, sort_keys=True))
            else:
                print(f"{report['target']}: {report['adoptable']}/{report['public_top_level_functions']} adoptable source functions")
                for name in report['accepted']:
                    print(f"  + {name}")
                for name, data in report['rejected'].items():
                    print(f"  - {name}: {data['code']} {data['reason']}")
            return 0
        except (BError, OSError, RuntimeError) as exc:
            if args.json:
                print(json.dumps({"status": "rejected", "error": {"code": getattr(exc, "code", "E_ADOPT"), "message": str(exc)}}, ensure_ascii=False))
            else:
                print(f"B adopt-audit: {exc}", file=sys.stderr)
            return 1

    if args.command == "audit":
        from .audit import audit_python
        try:
            if not args.target.startswith("py:"):
                raise BError("E_IMPORT", "audit currently accepts py:module only")
            data = audit_python(args.target[3:]).to_dict()
            if args.json:
                print(json.dumps(data, ensure_ascii=False, sort_keys=True))
            else:
                print(f"{data['target']}: {data['static_signatures']}/{data['public_direct_functions']} direct public functions supported")
                print(f"  named re-exports: {data['named_reexports']}; star re-exports: {data['star_reexports']}; classes: {data['public_classes']}")
                print("  Note: this is NOT total package/API coverage; runtime behavior is not verified")
            return 0
        except (BError, OSError, RuntimeError) as exc:
            if args.json:
                print(json.dumps({"status": "rejected", "error": {"code": getattr(exc, "code", "E_METADATA"), "message": str(exc)}}))
            else:
                print(f"B audit: {exc}", file=sys.stderr)
            return 1
    if args.command == 'inspect':
        from .inspection import project_report, python_report
        from .netmeta import manifest, describe_live
        try:
            backend, _, target_path = args.target.partition(':')
            if args.target.startswith('py:'):
                if args.live or args.verify:
                    raise BError('E_USAGE', '--live and --verify apply to host metadata snapshots')
                result = python_report(target_path)
            elif args.target.startswith('js:'):
                from .jsmeta import describe
                if args.live or args.verify:
                    raise BError('E_USAGE', '--live and --verify apply to host metadata snapshots')
                result = describe(args.target[3:])
            elif backend in ('go', 'rust', 'cs') and target_path.startswith(('./', '../', '/')):
                if args.verify:
                    raise BError('E_USAGE', 'Local projects have no checked-in metadata snapshot')
                result = project_report(backend, target_path)
            elif args.target.startswith('net:'):
                current = describe_live() if (args.live or args.verify) else manifest()
                if args.verify and current != manifest():
                    raise BError('E_METADATA', 'Live .NET signatures differ from checked-in manifest')
                name = args.target[4:]
                if name not in current['types']:
                    raise BError('E_IMPORT', f'No .NET host signatures for {name}')
                result = {'target': args.target, 'origin': current['runtime'],
                          'provenance': 'live-reflection' if args.live or args.verify else 'verified-snapshot',
                          'signatures': [dict(name=m['name'], parameters=m['params'],
                                              result=m['result'], min_arity=len(m['params']))
                                         for m in current['types'][name]],
                          'behavior_proven': False}
            elif args.target.startswith('go:'):
                from . import gometa
                current = gometa.describe_live() if (args.live or args.verify) else gometa.manifest()
                if args.verify and current != gometa.manifest():
                    raise BError('E_METADATA', 'Live Go signatures differ from checked-in manifest')
                name = args.target[3:]
                if name not in current['packages']:
                    raise BError('E_IMPORT', f'No Go host signatures for {name}')
                result = {'target': args.target, 'origin': current['runtime'],
                          'provenance': 'live-go-host' if args.live or args.verify else 'verified-go-snapshot',
                          'signatures': [dict(name=m['name'], parameters=m['params'],
                                              result=m['result'], min_arity=len(m['params']))
                                         for m in current['packages'][name]],
                          'behavior_proven': False}
            elif args.target.startswith('rs:'):
                from . import rsmeta
                current = rsmeta.describe_live() if (args.live or args.verify) else rsmeta.manifest()
                if args.verify and current != rsmeta.manifest():
                    raise BError('E_METADATA', 'Live Rust signatures differ from checked-in manifest')
                name = args.target[3:]
                if name not in current['modules']:
                    raise BError('E_IMPORT', f'No Rust host signatures for {name}')
                result = {'target': args.target, 'origin': current['runtime'],
                          'provenance': 'live-rs-host' if args.live or args.verify else 'verified-rs-snapshot',
                          'signatures': [dict(name=m['name'], parameters=m['params'],
                                              result=m['result'], min_arity=len(m['params']))
                                         for m in current['modules'][name]],
                          'behavior_proven': False}
            else:
                raise BError('E_IMPORT', 'Expected py:, js:, net:, go:, rs:, rust:./project or cs:./project')
            if args.symbol is not None:
                result['signatures'] = [row for row in result['signatures'] if row['name'] == args.symbol]
                reason = result.get('skipped', {}).get(args.symbol)
                if not result['signatures']:
                    detail = f" ({reason})" if reason else ""
                    raise BError('E_METADATA', f"No supported signature for {args.target}.{args.symbol}{detail}")
                if 'skipped' in result:
                    result['skipped'] = {}
            if args.json:
                print(json.dumps(result, ensure_ascii=False))
            else:
                provenance = result['provenance']
                if args.symbol:
                    provenance = result['signatures'][0].get('provenance', provenance)
                print(f"{result['target']} ({provenance})")
                for row in result['signatures']:
                    print(f"  {row['name']}({', '.join(row['parameters'])}) -> {row['result']}")
            return 0
        except (BError, OSError, RuntimeError) as exc:
            if args.json:
                print(json.dumps({'status':'rejected', 'error':{'code':getattr(exc, 'code','E_METADATA'),
                                                              'message':str(exc)}}))
            else:
                print(f'B inspect: {exc}', file=sys.stderr)
            return 1
    machine = args.command == "check" and args.json
    try:
        use_rules = args.command != "check" or not args.no_conditional_guarantees
        result = compile_file(args.file, conditional_guarantees=use_rules,
                              delta_path=getattr(args, "delta", None))
        hints = []
        if args.command == "check" and args.explain:
            from .guidance import guidance
            hints = guidance(result.ir, result.analysis, conditional_guarantees=use_rules)
        unresolved = [o for o in result.analysis.obligations if o.status != "proved"]
        pending_unresolved = ([o for o in result.pending_analysis.obligations if o.status != "proved"]
                              if result.pending_analysis is not None else [])
        rejection = None
        if args.strict and result.diagnostics:
            rejection = BError("E_STRICT", "Unresolved checks: " + "; ".join(d.code for d in result.diagnostics))
        elif args.command == "check" and args.require_proofs and unresolved:
            rejection = BError("E_PROOF_REQUIRED", f"{len(unresolved)} obligation(s) lack a static proof")
        elif args.command == "check" and args.require_proofs and pending_unresolved:
            rejection = BError("E_PROOF_REQUIRED", f"{len(pending_unresolved)} obligation(s) in the pending revision lack a static proof")
        lock_report = None
        if args.command == "check" and getattr(args, "lock", None) is not None and rejection is None:
            from .lock import verify_lock
            lock_data = json.loads(args.lock.read_text(encoding="utf-8"))
            lock_report = verify_lock(read_source(args.file), lock_data, source_file=args.file, strict=args.strict)
        joint_checks = []
        if args.command == "check" and args.joint:
            from .joint_cli import describe, run_checks
            joint_checks = run_checks(result.ir, args.joint)
            failed = [row for row in joint_checks if row["status"] != "passed"]
            if failed and rejection is None:
                first = failed[0]
                code = first.get("code", "E_JOINT_" + first["status"].upper())
                rejection = BError(code, f"{len(failed)} of {len(joint_checks)} joint requirements did not pass")
            if not machine:
                for row in joint_checks:
                    print(describe(row), file=sys.stdout if row["status"] == "passed" else sys.stderr)
        if rejection and not machine:
            if args.command == "check":
                for item in unresolved:
                    print(item.describe(), file=sys.stderr)
                for item in pending_unresolved:
                    print(f"Pending handoff: {item.describe()}", file=sys.stderr)
                for hint in hints:
                    print(f"{hint['caller']} [{hint['site']}] {hint['detail']} {hint['suggestion']}", file=sys.stderr)
            raise rejection
        if args.command == "ir":
            print(json.dumps((result.optimized_ir if args.optimized else result.ir).to_dict(), ensure_ascii=False, indent=2, sort_keys=True))
        elif args.command == "build":
            if args.target == "web":
                from .lowering_web import WebLowerer
                code = WebLowerer().lower_web(result.optimized_ir)
            elif args.target == "js":
                from .lowering_js import JavaScriptLowerer
                code = JavaScriptLowerer().lower(result.optimized_ir)
            else:
                code = result.source
            if args.output is None:
                print(code, end="")
            else:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                native.output_ok(args.file, args.output)
                native.publish(code.encode(), args.output)
        elif args.command == "check" and args.library_examples and not rejection:
            from .library_examples import run_each
            results = run_each(result.ir)
            if machine:
                print(json.dumps({"status": "accepted", "library_examples": results}, ensure_ascii=False))
            else:
                for row in results:
                    print(f"{row['status']}: {row['example']}" + (f"\n    {row['message']}" if "message" in row else ""))
                print(f"B check: {sum(r['status'] == 'holds' for r in results)} of {len(results)} library example(s) hold")
            return int(any(r["status"] != "holds" for r in results))
        elif args.command == "check":
            if machine:
                print(json.dumps({
                    "status": "rejected" if rejection else "accepted", "language": "B", "spec": SPEC_VERSION,
                    **({"error": {"code": rejection.code, "message": rejection.message}} if rejection else {}),
                    "contract_analysis": result.analysis.to_dict(),
                    **({"pending_analysis": result.pending_analysis.to_dict()} if result.pending_analysis is not None else {}),
                    "conditional_guarantees": use_rules,
                    **({"joint_checks": joint_checks} if joint_checks else {}),
                    **({"lock_verification": lock_report} if lock_report is not None else {}),
                    **({"guidance": hints} if args.explain else {}),
                    "strict": args.strict,
                    "diagnostics": [vars(d) for d in result.diagnostics],
                    "assumed_foreign_contracts": result.assumptions,
                    "behavior_proven": False,
                    "detected_effects": list(result.ir.detected_effects),
                    "permitted_effects": list(result.ir.permitted_effects) if result.ir.permitted_effects is not None else None,
                    "function_contracts": [{"name": s.name, "declared_pure": s.declared_pure,
                       "effects": list(s.effects), "postcondition_status": s.verification,
                       "precondition_runtime_checked": s.requires is not None} for s in result.ir.statements if s.op == "fn"],
                }, ensure_ascii=False))
            else:
                for d in result.diagnostics:
                    print(f"{d.level.upper()} {d.code}: {d.message}")
                for item in unresolved:
                    if item.kind == "nonzero":
                        print(item.describe())
                for hint in hints:
                    print(f"{hint['caller']} [{hint['site']}] {hint['detail']} {hint['suggestion']}")
                for assumption in result.assumptions:
                    print(f"ASSUMED FOREIGN CONTRACT: {assumption}")
                print(f"B check: {len(result.diagnostics)} warning(s), {len(unresolved)} unproved obligation(s)")
                if result.pending_analysis is not None:
                    print(f"Pending handoff: {len(pending_unresolved)} unproved obligation(s)")
            return 1 if rejection else 0
        elif args.command == "run":
            if args.backend == "js":
                import shutil, subprocess, tempfile
                from .lowering_js import JavaScriptLowerer
                node = shutil.which("node")
                if not node:
                    raise BError("E_BACKEND", "Node.js is required for --backend js")
                js_code = JavaScriptLowerer().lower(result.optimized_ir)
                with tempfile.NamedTemporaryFile("w", suffix=".cjs", dir=str(args.file.resolve().parent), delete=True, encoding="utf-8") as tmp:
                    tmp.write(js_code)
                    tmp.flush()
                    proc = subprocess.run([node, tmp.name], check=False)
                    return proc.returncode
            namespace = {"__name__": "__b_program__"}
            if any(s.op == "import" and s.backend == "js" for s in result.ir.statements):
                namespace["__file__"] = str(args.file.resolve())
            try:
                exec(result.code, namespace, namespace)
            finally:
                if "_b_js_session" in namespace:
                    namespace["_b_js_session"].close()
        return 0
    except (BError, OSError, RuntimeError, AssertionError, ImportError, ValueError, TypeError, ZeroDivisionError) as exc:
        if machine:
            print(json.dumps({
                "status": "rejected", "language": "B", "spec": SPEC_VERSION,
                "error": {"code": getattr(exc, "code", "E_RUNTIME"), "message": str(exc)},
            }, ensure_ascii=False))
        else:
            print(f"B {args.command}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
