"""Reproduce the exact-seed native timestamp experiment without changing a Bee installation."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tarfile
import tempfile

from clock_lower import lower
from normalize_lower import lower_normalize
from raw_vtt_trial import HERE, generated, load_policy, verify, want

ENGINE = "885b1f799aa1436d64f6d22de6be6e5307fe6e8a"  # Exact #72 tree.
RAW = "016000affbebf5b4bb9d990eefb477b264459695cc5015629188e546accd4327"
PREFIX = "__m_vtt__"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def patch(src, old, new):
    if src.count(old) != 1:
        raise ValueError(f"engine patch did not find exactly one {old!r}")
    return src.replace(old, new)


def without_prefix(value):
    if isinstance(value, dict):
        return {key: (val.removeprefix(PREFIX)
                      if key in ("name", "value") and isinstance(val, str) else without_prefix(val))
                for key, val in value.items()}
    if isinstance(value, list):
        return [without_prefix(item) for item in value]
    return value


def prepare(engine, root, markup, cues=False, report=False, normalize=False):
    snapshot = subprocess.check_output(
        ["git", "-C", engine, "archive", ENGINE, "b_lang/nativevm"], timeout=45)
    with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
        archive.extractall(root, filter="data")
    vm = root / "b_lang/nativevm"
    base, lab = root / "base-bvm", root / "aot-bvm"
    go = ["go", "build", "-buildvcs=false", "-trimpath"]
    subprocess.run([*go, "-o", base, "."], cwd=vm, check=True, timeout=120)
    raw, profile = root / "application.comb", root / "profile.comb"
    for src, out in (("raw-vtt-audit.bee", raw), ("vtt_profile.bee", profile)):
        subprocess.run([base, "build", HERE / src, "--edition", "0.38", "--target", "comb", "-o", out],
                       check=True, timeout=30)
    if digest(raw.read_bytes().strip()) != RAW:
        raise ValueError("the checked raw application is not the fixed laboratory input")
    app, module = json.loads(raw.read_bytes()), json.loads(profile.read_bytes())
    all_fns = {node["name"]: node for node in app["statements"] if node["op"] == "fn"}
    local = {node["name"]: node for node in module["statements"] if node["op"] == "fn"}
    for name in ("clock_value", "minute", "digits"):
        if without_prefix(all_fns[PREFIX + name]) != local[name]:
            raise ValueError(f"linked function {name} differs from the lowered function")
    kernel = root / "clock_kernel.go"
    kernel.write_text(lower(app if markup else module, markup=markup, cues=cues, report=report), encoding="utf-8")
    ir = (vm / "ir.go").read_text()
    ir = patch(ir, 'import (\n', 'import (\n\t"crypto/sha256"\n')
    ir = patch(ir, 'type program struct {\n', 'type program struct {\n\tlabClock bool\n')
    ir = patch(ir, '\tcheckProgram(&p)\n',
               f'\tcheckProgram(&p)\n\tp.labClock = fmt.Sprintf("%x", sha256.Sum256(bytes.TrimSpace(raw))) == "{RAW}"\n')
    machine = (vm / "machine.go").read_text()
    machine = patch(machine, 'type machine struct {\n', 'type machine struct {\n\tlabClock bool\n')
    machine = patch(machine, 'm := machine{global:', 'm := machine{labClock: p.labClock, global:')
    guard = '\trequire(len(args) == len(f.Parameters), "wrong function arity")\n'
    machine = patch(machine, guard, guard + '''
    if m.labClock && m.work == nil && f.Name == "__m_vtt__clock_value" && len(args) == 1 {
        if s, ok := args[0].(string); ok {
            if n, ok := compiledClock(s); ok { return big.NewInt(n) }
        }
    }
''')
    if markup:
        machine = patch(machine, guard, guard + '''
        if m.labClock && m.work == nil && len(args) == 1 {
            if s, ok := args[0].(string); ok {
                switch f.Name {
                case "plain":
                    if result, ok := compiledPlain(s); ok {
                        if result == nil { return nil }
                        return *result
                    }
                case "sound_effect":
                    return compiledEffect(s)
                }
            }
        }
        ''')
    if cues:
        decl = 'type machine struct {\n'
        machine = patch(machine, decl, decl + 'labLines []string\nlabLinesChecked bool\n')
        machine = patch(machine, guard, guard + '''
        if m.labClock && m.work == nil && f.Name == "make_raw_cue" && len(args) == 2 {
            lo, lok := args[0].(*big.Int)
            hi, hok := args[1].(*big.Int)
            if lok && hok && lo.IsInt64() && hi.IsInt64() {
                if !m.labLinesChecked {
                    m.labLinesChecked = true
                    if items, yes := m.global.get("lines").([]any); yes {
                        text := make([]string,len(items))
                        for i, item := range items {
                            s, yes := item.(string)
                            if !yes { text = nil; break }
                            text[i] = s
                        }
                        m.labLines = text
                    }
                }
                if m.labLines != nil {
                    if r, ok := compiledCue(lo.Int64(),hi.Int64(),m.labLines); ok {
                        value := newObject()
                        value.set("line",big.NewInt(r.line))
                        value.set("id",r.id)
                        value.set("start",big.NewInt(r.start))
                        value.set("end",big.NewInt(r.end))
                        value.set("text",r.text)
                        value.set("valid",r.valid)
                        return value
                    }
                }
            }
        }
        ''')
    if report:
        machine = patch(machine, guard, guard + '''
        if m.labClock && m.work == nil && f.Name == "scan" && len(args) == 4 {
            if state, ok := m.labCompiledReport(args); ok { return state }
        }
        ''')
        kernel.write_text(kernel.read_text().replace('"math"','"math"\n"math/big"') + REPORT_BRIDGE)
    if normalize:
        machine = patch(machine, guard, guard + """
        if m.labClock && m.work == nil && f.Name == "normalize_words" && len(args) == 1 {
            if s, ok := args[0].(string); ok {
                if text, ok := compiledNormalize(s); ok { return text }
            }
        }
        """)
        kernel.write_text(kernel.read_text() + lower_normalize(app))
    overlays = {}
    for filename, code in {"ir.go": ir, "machine.go": machine, "lab_clock_kernel.go": kernel.read_text()}.items():
        edited = root / filename
        edited.write_text(code, encoding="utf-8")
        overlays[str(vm / filename)] = str(edited)
    overlay = root / "overlay.json"
    overlay.write_text(json.dumps({"Replace": overlays}), encoding="utf-8")
    subprocess.run([*go, "-overlay", overlay, "-o", lab, "."], cwd=vm, check=True, timeout=120)
    return vm, raw, base, lab, overlays

REPORT_BRIDGE = '''
func bridgeSmallInt(value any) (int64, bool) {
 n, yes := value.(*big.Int)
 if !yes || !n.IsInt64() { return 0,false }
 return n.Int64(),true
}
func (m *machine) labCompiledReport(params []any) (*object,bool) {
 var a [4]int64
 for i,v:=range params {
  n,ok:=bridgeSmallInt(v); if !ok { return nil,false }
  a[i]=n
 }
 values,ok:=m.global.get("cues").([]any)
 if !ok { return nil,false }
 cues:=make([]beeCue,len(values))
 for i,value:=range values {
  obj,yes:=value.(*object)
  if !yes { return nil,false }
  line,a:=bridgeSmallInt(obj.data["line"])
  id,b:=obj.data["id"].(string)
  start,c:=bridgeSmallInt(obj.data["start"])
  end,d:=bridgeSmallInt(obj.data["end"])
  words,e:=bridgeSmallInt(obj.data["words"])
  effect,f:=obj.data["effect"].(bool)
  if !(a&&b&&c&&d&&e&&f) { return nil,false }
  cues[i]=beeCue{line,id,start,end,words,effect}
 }
 state,ok:=compiledScan(a[0],a[1],a[2],a[3],cues)
 if !ok { return nil,false }
 findings:=make([]any,len(state.findings))
 for i,n:=range state.findings {
  obj:=newObject()
  obj.set("line",big.NewInt(n.line))
  obj.set("id",n.id)
  obj.set("issue",n.issue)
  findings[i]=obj
 }
 value:=newObject()
 value.set("speech",big.NewInt(state.speech))
 value.set("sound",big.NewInt(state.sound))
 value.set("findings",findings)
 return value,true
}
'''


def compare(engine, rust, pairs, rows, markup, cues, report, normalize=False):
    with tempfile.TemporaryDirectory(prefix="bee-clock-aot-") as work:
        root = Path(work)
        vm, raw, base, lab, overlays = prepare(engine, root, markup, cues, report)
        readers = {"base": base, "aot": lab}
        if markup:
            control_name = "cue-only" if report else "markup-only" if cues else "clock-only"
            control = root / control_name
            control.mkdir()
            _, _, _, intermediate, _ = prepare(engine, control, cues, report)
            readers[control_name] = intermediate
        if normalize:
            norm = root / "normalization"
            norm.mkdir()
            vm, raw, _, normalized, overlays = prepare(engine, norm, markup, cues, report, normalize=True)
            readers["normalization"] = normalized
        meter = root / "meter"
        subprocess.run(["cc", "-std=c11", "-O2", HERE / "resource_meter.c",
                        "-o", meter], check=True, timeout=30)
        verify(base, rust, 0, rows)
        verify(lab, rust, 0, rows)
        if normalize:
            verify(normalized, rust, 0, rows)
        commands = {"rust": [rust]}
        for name, reader in readers.items():
            for kind in ("native", "hive"):
                dest = root / f"{name}.{kind}"
                subprocess.run([reader, "build", HERE / "raw-vtt-audit.bee", "--edition", "0.38",
                                "--target", kind, "-o", dest], check=True, timeout=30)
                commands[f"{name}/{kind}"] = [dest] if kind == "native" else [reader, "run", dest]
        archives = {name: (root / f"{name}.hive").read_bytes() for name in readers}
        assert all(archive == archives["base"] for archive in archives.values())
        print("Identical Hive SHA-256:", digest(archives["aot"]))

        test_code = (HERE / "clock_lab_activation.go.txt").read_text()
        test_file = root / "activation.go"
        test_file.write_text(test_code, encoding="utf-8")
        overlays[str(vm / "lab_clock_kernel_test.go")] = str(test_file)
        overlay = root / "tests.json"
        overlay.write_text(json.dumps({"Replace": overlays}), encoding="utf-8")
        subprocess.run(["go", "test", "-buildvcs=false", "-overlay", overlay,
                        "-run", "^TestLaboratoryClockActivatesOnlyForExactComb$", "."],
                       cwd=vm, check=True, timeout=120, env={**os.environ,
                           "BEE_AOT_COMB": str(raw),
                           "BEE_AOT_DELIVERED": str(root / ("normalization.native" if normalize else "aot.native")),
                           "BEE_AOT_HIVE": str(root / "aot.hive"),
                           "BEE_TEST_NORMALIZE": str(int(normalize)),
                           "BEE_TEST_MARKUP": str(int(markup)), "BEE_TEST_CUES": str(int(cues)), "BEE_TEST_REPORT": str(int(report))})
        policy = load_policy("python", 2)
        rng = random.Random(243)
        samples = {}
        for label, payload in (("empty", b"WEBVTT\n"), ("262 raw cues", generated(262).encode()),
                               (f"{rows:,} raw cues", generated(rows).encode())):
            expected = want(payload, policy)
            samples[label] = []
            for i in range(pairs):
                order = list(commands)
                rng.shuffle(order)
                run = {}
                for name in order:
                    cache = root / (name.replace("/", "-") + f"-{i}-" + label[:3])
                    stats = root / "stats"
                    done = subprocess.run([meter, stats, *commands[name]], capture_output=True,
                                          input=payload, check=True, timeout=45, cwd=root,
                                          env={"PATH": "", "BPACK_CACHE": str(cache), "HOME": work})
                    assert not done.stderr and json.loads(done.stdout) == expected
                    ms, rss = stats.read_text().split()
                    run[name] = {"ms": float(ms), "rss_kib": int(rss)}
                samples[label].append(run)
            print(label, "median ms:", {name: round(statistics.median(r[name]["ms"]
                   for r in samples[label]), 2) for name in commands}, flush=True)
        return samples


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("engine_repo", type=Path)
    p.add_argument("rust_comparator", type=Path)
    p.add_argument("--pairs", type=int, default=7)
    p.add_argument("--rows", type=int, default=25000)
    p.add_argument("--json", type=Path)
    p.add_argument("--markup", action="store_true")
    p.add_argument("--cues", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--normalize", action="store_true", help="compare scalar replacement lowering with report-only")
    args = p.parse_args()
    if sys.platform != "linux" or args.pairs < 1 or args.rows < 1:
        p.error("Linux, a positive pair count and a positive cue count are required")
    if args.normalize and not args.report:
        p.error("--normalize requires --report")
    result = compare(args.engine_repo.resolve(strict=True), args.rust_comparator.resolve(strict=True),
                     args.pairs, args.rows, args.markup or args.cues or args.report, args.cues or args.report, args.report, args.normalize)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
