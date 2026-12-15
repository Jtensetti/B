package main

import (
	"fmt"
	"testing"
)

func TestReorderedParameterChecksEveryCell(t *testing.T) {
	m := &machine{records: map[string][]field{
		"Box":   {{"item", "Item"}, {"name", "Text"}, {"size", "Int"}},
		"Other": {{"size", "Int"}, {"item", "Item"}, {"name", "Text"}},
		"Item":  {{"code", "Int"}},
	}}
	input := newTypedObject([]string{"name", "size", "item"})
	input.setTyped(0, "Å")
	input.setTyped(1, integer(2))
	input.setTyped(2, parseJSON(`{"code":1}`))
	second := input.copy()
	pair := []any{input, second}
	for _, tc := range []struct {
		v   any
		typ string
	}{{input, "Box"}, {pair, "List[Box]"}, {pair, "List[Other]"}} {
		want := render(m.guard(tc.v, tc.typ), "compact")
		got := m.guardParameter(tc.v, tc.typ)
		if render(got, "compact") != want {
			t.Fatalf("%s changed field order", tc.typ)
		}
	}
	const typ = "List[Box]"
	projected := m.guardParameter(pair, typ).([]any)
	if projected[0].(*object).value(0) != input.value(2) {
		t.Error("canonical nested cell was copied")
	}
	if before, after := testing.AllocsPerRun(25, func() { m.guard(pair, typ) }), testing.AllocsPerRun(25, func() { m.guardParameter(pair, typ) }); after >= before {
		t.Errorf("reordering allocated %.0f objects, general guard %.0f", after, before)
	}
	original := render(input, "compact")
	updated := projected[0].(*object).copy()
	updated.set("name", "changed")
	if render(input, "compact") != original || render(projected[0], "compact") == render(updated, "compact") {
		t.Fatal("updating the projected row changed another value")
	}
	for _, bad := range []any{parseJSON(`{"code":"x"}`), nil, parseJSON(`{"code":7,"extra":false}`)} {
		second.setTyped(2, bad)
		want, diag := jsonObservation(func() any { return m.guard(pair, typ) })
		got, err := jsonObservation(func() any { return m.guardParameter(pair, typ) })
		if got != want || err != diag {
			t.Fatalf("second row: %q %q, want %q %q", got, err, want, diag)
		}
	}
}

func TestParameterOrderPermutations(t *testing.T) {
	m := &machine{records: map[string][]field{}}
	for n := 2; n <= maxDenseFields; n++ {
		fields := make([]field, n)
		typ := fmt.Sprintf("Row%d", n)
		for i := range fields {
			fields[i] = field{fmt.Sprintf("k%d", i), "Int"}
		}
		m.records[typ] = fields
		for shift := 1; shift < n; shift++ {
			keys := make([]string, n)
			for i := range keys {
				keys[i] = fields[(i+shift)%n].Name
			}
			row := newTypedObject(keys)
			for i := range keys {
				row.setTyped(i, integer(i))
			}
			if got, want := render(m.guardParameter(row, typ), "compact"), render(m.guard(row, typ), "compact"); got != want {
				t.Fatalf("width %d rotation %d: %s vs %s", n, shift, got, want)
			}
		}
	}
}

func TestParameterOrderFallback(t *testing.T) {
	m := &machine{records: map[string][]field{
		"Sample":   {{"n", "Float"}, {"label", "Text"}},
		"Repeated": {{"n", "Float"}, {"n", "Text"}},
	}}
	row := newTypedObject([]string{"label", "n"})
	row.setTyped(0, "x")
	row.setTyped(1, 1.5)
	converted := row.copy()
	converted.setTyped(1, integer(2))
	faulty := row.copy()
	faulty.setTyped(1, "bad")
	for _, rules := range []int{1, 2} {
		m.rules = rules
		for _, typ := range []string{"List[Sample]", "List[Repeated]"} {
			for _, extra := range []any{converted, faulty, parseJSON(`{"n":1.5,"label":"x"}`), parseJSON(`{"n":1.5}`)} {
				values := []any{row, extra, converted}
				want, diag := jsonObservation(func() any { return m.guard(values, typ) })
				got, err := jsonObservation(func() any { return m.guardParameter(values, typ) })
				if got != want || err != diag {
					t.Fatalf("rules %d %s: %q %q, want %q %q", rules, typ, got, err, want, diag)
				}
			}
		}
	}
}

func BenchmarkAlternatingParameterOrders(b *testing.B) {
	fields := []field{{"id", "Int"}, {"name", "Text"}, {"open", "Bool"}, {"size", "Int"}}
	m := &machine{records: map[string][]field{"Item": fields}}
	orders := [][]string{
		{"name", "id", "open", "size"},
		{"open", "size", "name", "id"},
		{"size", "open", "id", "name"},
		{"id", "size", "name", "open"},
	}
	rows := make([]*object, len(orders))
	for i, keys := range orders {
		rows[i] = newTypedObject(keys)
		for j, key := range keys {
			switch key {
			case "id", "size":
				rows[i].setTyped(j, integer(i+j))
			case "name":
				rows[i].setTyped(j, "item")
			case "open":
				rows[i].setTyped(j, true)
			}
		}
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		if got := m.guardParameter(rows[i%len(rows)], "Item"); got == nil {
			b.Fatal("missing projection")
		}
	}
}

func TestAlternatingParameterOrdersReusePlans(t *testing.T) {
	fields := []field{{"id", "Int"}, {"name", "Text"}, {"open", "Bool"}, {"size", "Int"}}
	m := &machine{records: map[string][]field{"Item": fields}}
	orders := [][]string{
		{"name", "id", "open", "size"},
		{"open", "size", "name", "id"},
		{"size", "open", "id", "name"},
		{"id", "size", "name", "open"},
	}
	rows := make([]*object, len(orders))
	for i, keys := range orders {
		rows[i] = newTypedObject(keys)
		for j, key := range keys {
			switch key {
			case "id", "size":
				rows[i].setTyped(j, integer(i+j))
			case "name":
				rows[i].setTyped(j, "item")
			case "open":
				rows[i].setTyped(j, true)
			}
		}
		if got, want := render(m.guardParameter(rows[i], "Item"), "compact"), render(m.guard(rows[i], "Item"), "compact"); got != want {
			t.Fatalf("layout %d: %s, want %s", i, got, want)
		}
	}
	index := 0
	if allocs := testing.AllocsPerRun(25, func() {
		m.guardParameter(rows[index%len(rows)], "Item")
		index++
	}); allocs > 1 {
		t.Fatalf("cached alternating layouts allocated %.0f objects, want at most the result", allocs)
	}
}
