package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"math/big"
	"strings"
	"testing"
)

func TestProjectionOnlyReducesClosedUses(t *testing.T) {
	for _, edition := range []string{"0.38", "0.39-preview"} {
		const source = `record Sample { label: Text, delta: Int }
let data: List[Sample] = read_json(read_input())
let readings = [item.delta for item in data where item.label != "other" and item.delta > -20]
print tally(readings)
print total(readings)
print total([17 for item in data where item.label == "bee"])
print total(readings)
`
		const input = `[{"delta":9223372036854775808,"label":"bee"},{"label":"other","delta":3},{"label":"bee","delta":-5},{"label":"bee","delta":-25}]`
		for _, suffix := range []string{"", "print readings\n"} {
			p, _ := compileSource("sample.bee", source+suffix, edition, nil)
			raw, err := json.Marshal(p)
			if err != nil {
				t.Fatal(err)
			}
			for _, empty := range []bool{false, true} {
				text, want, projected := input, "2\n9223372036854775803\n51\n9223372036854775803\n", "[9223372036854775808, -5]\n"
				if empty {
					text, want, projected = "[]", "0\n0\n0\n0\n", "[]\n"
				}
				if suffix != "" {
					want += projected
				}
				var out bytes.Buffer
				m := instantiate(loadProgram(raw), bufio.NewReader(strings.NewReader(text)), &out)
				_, reduced := m.global.raw("readings").(*projectionTotals)
				if reduced != (suffix == "") || out.String() != want {
					t.Fatalf("%s %q reduced=%v, got %q; want %q", edition, suffix, reduced, out.String(), want)
				}
			}
		}
	}
}

func TestProjectionFallbacksAndChangingLayouts(t *testing.T) {
	field := &expr{Op: "record_field", Type: "Int", Value: "change", Operands: []*expr{{Op: "name", Value: "x"}}}
	col := &expr{Op: "list_comp", Type: "List[Int]", Value: "x", Operands: []*expr{{Op: "name", Value: "xs"}, field}}
	sum := &expr{Op: "builtin", Type: "Int", Value: "sum", Operands: []*expr{col}}
	s := (&scope{}).child()
	keys := []string{"label", "change"}
	var rows []any
	for _, schema := range [][]string{keys, keys, {"change", "label"}, keys} {
		row := newTypedObject(schema)
		for i, k := range schema {
			if k == "change" {
				row.setTyped(i, integer(len(rows)+1))
			} else {
				row.setTyped(i, "value")
			}
		}
		rows = append(rows, row)
	}
	s.values["xs"] = rows
	got := projectIntegers(col, s)
	if got == nil || got.count != 4 || got.sum.Cmp(big.NewInt(10)) != 0 {
		t.Fatal(got)
	}
	for _, item := range []any{nil, 2.5, "invalid"} {
		row := newObject()
		if item != nil {
			row.set("change", item)
		}
		s.values["xs"] = append(rows, row)
		if projectIntegers(col, s) != nil {
			t.Fatal("mistakenly reduced a missing or non-integer field")
		}
		work := 500
		got, diag := jsonObservation(func() any { return (&machine{}).eval(sum, s) })
		want, err := jsonObservation(func() any { return (&machine{work: &work}).eval(sum, s) })
		if got != want || diag != err {
			t.Fatal(item, got, diag, want, err)
		}
	}
	col.Operands = append(col.Operands, &expr{Op: "core", Value: "read_line"})
	if projectIntegers(col, s) != nil {
		t.Fatal("planned an effectful predicate")
	}
	col.Operands = col.Operands[:2]
	col.Operands[1] = &expr{Op: "core", Type: "Int", Value: "read_line"}
	if projectIntegers(col, s) != nil {
		t.Fatal("planned an effectful projection")
	}
}
