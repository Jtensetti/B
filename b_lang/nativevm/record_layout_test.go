package main

import (
	"fmt"
	"slices"
	"strings"
	"testing"
)

func TestSmallNamedRecordPlanPreservesLayoutAndRowOwnership(t *testing.T) {
	program := `{"schema":"bir","version":2,"rules":1,"statements":[
	  {"op":"fn","name":"row","parameters":[{"name":"amount","type":"Int"}],"expression":{
	    "op":"record_make","value":{"record":"Invoice","fields":["value","label"]},
	    "operands":[{"op":"name","value":"amount"},{"op":"literal","value":"ä\\\""}]}}
	]}`
	code := loadProgram([]byte(program))
	e := code.Statements[0].Expression
	if e.record == nil || !slices.Equal(e.record.keys, []string{"value", "label"}) ||
		cap(e.record.keys) != len(e.record.keys) {
		t.Fatalf("unexpected layout: %v", e.record)
	}
	scope := (&scope{}).child()
	m := &machine{}
	scope.values["amount"] = integer(4)
	first := m.eval(e, scope).(*object)
	scope.values["amount"] = integer(7)
	second := m.eval(e, scope).(*object)
	if first.slots() == nil || second.slots() == nil {
		t.Fatal("expected independent inline records")
	}
	if render(first, "json") != `{"value": 4, "label": "ä\\\""}` ||
		render(second, "json") != `{"value": 7, "label": "ä\\\""}` {
		t.Fatalf("wrong retained rows: %s %s", render(first, "json"), render(second, "json"))
	}
	first.set("extra", "one")
	if _, ok := second.lookup("extra"); ok || !slices.Equal(second.keys, []string{"value", "label"}) {
		t.Fatal("extending a record changed a different row")
	}
	duplicate := strings.Replace(program, `"value","label"`, `"value","value"`, 1)
	e = loadProgram([]byte(duplicate)).Statements[0].Expression
	if e.record != nil || len(m.eval(e, scope).(*object).keys) != 1 {
		t.Fatal("duplicate field changed historical fallback")
	}
}

func TestRecordLayoutsPreserveValuesAndOrderAcrossUpdates(t *testing.T) {
	m := &machine{}
	for _, op := range []string{"record", "record_make"} {
		for _, n := range []int{1, 4, 5, maxDenseFields, maxDenseFields + 1} {
			t.Run(fmt.Sprintf("%s/%d", op, n), func(t *testing.T) {
				fields := make([]any, n)
				row := &expr{Op: op, Value: fields}
				want := newObject()
				for i := range fields {
					key := fmt.Sprintf("värde%d", i)
					fields[i] = key
					row.Operands = append(row.Operands, &expr{Op: "literal", Value: key})
					want.set(key, key)
				}
				if op == "record_make" {
					row.Value = map[string]any{"fields": fields}
				}
				validate(row)
				old := m.eval(row, nil).(*object)
				dense := n <= maxDenseFields
				if (row.record != nil) != dense || (old.slots() != nil) != dense || !equal(old, want) {
					t.Fatal("wrong layout or values", render(old, "json"))
				}
				key := fields[n-1].(string)
				update := &expr{Op: "record_with", Value: []any{key, key}, Operands: []*expr{
					{Op: "literal", Value: old}, {Op: "literal", Value: false}, {Op: "literal", Value: nil},
				}}
				validate(update)
				current := m.eval(update, nil).(*object)
				if current == old || (current.slots() != nil) != dense || !equal(old, want) {
					t.Fatal("replacement changed the source or lost the dense layout")
				}
				want.set(key, nil)
				if v, ok := current.lookup(key); !ok || v != nil {
					t.Fatal("missing explicit null")
				}
				current.set("extra", "text")
				want.set("extra", "text")
				if render(current, "json") != render(want, "json") || len(old.keys) != n || old.value(n-1) != key {
					t.Fatal("extension changed field order or another row")
				}
				fields[n-1] = fields[0]
				if n > 1 {
					validate(row)
					repeated := m.eval(row, nil).(*object)
					if row.record != nil || len(repeated.keys) != n-1 || repeated.value(0) != key {
						t.Fatal("duplicate names must retain the final value at the first position")
					}
				}
			})
		}
	}
}

func TestWideTypedJSONProjectionAndSchemaSharing(t *testing.T) {
	m := &machine{records: map[string][]field{
		"Row": {{"a", "Int"}, {"b", "Int"}, {"c", "Int"}, {"d", "Int"}, {"e", "Int"}},
	}}
	const input = `[{"e":5,"a":1,"d":4,"b":2,"c":3},{"a":1,"b":2,"c":3,"d":4,"e":6}]`
	rows, _, ok := m.scanTypedJSONRecords(input, "List[Row]")
	if !ok || !equal(rows, m.guard(parseJSON(input), "List[Row]")) {
		t.Fatal("typed JSON differs from the general reader")
	}
	keys := []string{"e", "b", "c", "d", "a", "unchanged"}
	other := newTypedObject(keys[:5])
	other.setTyped(0, integer(7))
	projection := rowField{key: "e", valid: true}
	for i, row := range []any{rows[0], rows[1], other, rows[0]} {
		got, found := projection.read(row)
		if !found || !equal(got, integer([]int{5, 6, 7, 5}[i])) || row.(*object).slots() == nil {
			t.Fatal("stale projection or unexpected map", i, got)
		}
	}
	other.set("new", true)
	if keys[5] != "unchanged" {
		t.Fatal("adding a field wrote through shared key capacity")
	}
}
