"""Go aliases can be private and nested. Defined types keep their own identity."""
import json
import shutil

import pytest
from test_go_multi_result_preview import cli, rejected, success

pytestmark = pytest.mark.skipif(not shutil.which("go"), reason="Go toolchain required")


PACKAGE = '''package labels

import "errors"

type label = string
type key = label
type octet = uint8
type packet = []octet
type groups = map[key][]packet
type note = *label
type id = int64
type pair = [2]id
type failure = error

func Collect(k key, data groups, raw packet, text note, seed pair, more ...id) (groups, note, id, failure) {
    if k == "" { return nil, nil, 0, errors.New("empty key") }
    data[k] = append(data[k], raw)
    total := seed[0] + seed[1]
    for _, n := range more { total += n }
    return data, text, total, nil
}

type Distinct string
type indirect = Distinct
func Named(x Distinct) string { return string(x) }
func Nested() []indirect { return nil }
'''
IMPORT = 'use go:"./labels" as lib\n'


def test_preview_recursive_go_aliases(tmp_path):
    package = tmp_path / "labels"
    package.mkdir()
    (package / "go.mod").write_text("module local/labels\n\ngo 1.22\n", encoding="utf-8")
    (package / "labels.go").write_text(PACKAGE, encoding="utf-8")
    source = tmp_path / "collect.bee"
    program = IMPORT + '''let initial = {"å": [[255, 0]]}
let first = lib.Collect(read_input(), initial, [128], none, [9007199254740993, 1], [2, 3])
let values: Dict[Text, List[List[Int]]] = first.v0
let absent: Option[Text] = first.v1
let total: Int = first.v2
let second = lib.Collect("å", values, [42], "räv", [0, 0], [])
print write_typed_json(second.v0)
print absent ?? "absent"
print second.v1 ?? "missing"
print total
'''
    source.write_text(program, encoding="utf-8")
    success(cli(source, "check"))
    rows = success(cli(source, "run", data="å".encode()))
    assert json.loads(rows[0]) == {"å": [[255, 0], [128], [42]]}
    assert rows[1:] == ["absent", "räv", "9007199254740999"]
    rejected(cli(source, "run"), b".Collect: empty key")
    for expression in ('lib.Named("x")', 'lib.Nested()'):
        source.write_text(IMPORT + "print " + expression + "\n", encoding="utf-8")
        rejected(cli(source, "check"), b"E_FOREIGN")
