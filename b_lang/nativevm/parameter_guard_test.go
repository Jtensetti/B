package main

import (
	"math"
	"strings"
	"testing"
)

func TestBorrowCanonicalParameterWithoutLosingValueSemantics(t *testing.T) {
	m := &machine{guardParameters: true, records: map[string][]field{
		"Page": {{"items", "List[Item]"}, {"options", "Dict[Text, Text]"}},
		"Item": {{"text", "Text"}, {"path", "List[Int]"}, {"flag", "Bool"}},
	}}
	input := `{"items":[{"text":"ö","path":[3,1,2],"flag":true}],"options":{"x":"y"}}`
	page := parseJSON(input).(*object)
	if m.guardParameter(page, "Page") != page {
		t.Fatal("canonical structured parameter copied")
	}
	if allocs := testing.AllocsPerRun(30, func() {
		m.guardParameter(page, "Page")
	}); allocs >= testing.AllocsPerRun(30, func() { m.guard(page, "Page") }) {
		t.Fatal("no reduction in allocated objects")
	}
	// A borrowed parameter escapes through a return, then gets updated.
	m.global = (&scope{}).child()
	fn := &stmt{Parameters: []field{{"x", "Page"}}, Expression: &expr{Op: "name", Value: "x"}}
	out := m.call(fn, []any{page}).(*object)
	modified := out.copy()
	modified.set("options", newObject())
	path := out.value(0).([]any)[0].(*object).value(1).([]any)
	if render(sortedValues(path), "compact") != "[1,2,3]" || render(page, "compact") != input {
		t.Fatal("update or sort changed a caller's value")
	}
}

func TestParameterGuardAgreesWithCopyOnConversionsAndFailures(t *testing.T) {
	m := &machine{records: map[string][]field{
		"Item":  {{"n", "Float"}, {"label", "Option[Text]"}},
		"Wide":  {{"a", "Int"}, {"b", "Int"}, {"c", "Text"}, {"d", "Bool"}, {"e", "List[Int]"}},
		"Text":  {{"n", "Int"}},
		"Color": {{"n", "Int"}},
		"Tag":   {{"n", "Int"}},
	}, enums: map[string]map[string][]field{"Tag": {"yes": {{"x", "Float"}}}}}
	for _, rules := range []int{1, 2} {
		m.rules = rules
		for _, tc := range []struct{ typ, input string }{
			{"Item", `{"n":1,"extra":false}`},
			{"List[Item]", `[{"label":"A","n":1},{"n":2.5}]`},
			{"List[Wide]", `[{"a":1,"b":2,"c":"A","d":true,"e":[1,2,false]}]`},
			{"Wide", `{"a":1,"b":2,"c":"A","d":false,"e":[1,"x"]}`},
			{"Wide", `{"a":1,"b":"bad","d":false,"e":[3]}`},
			{"List[Text]", `["x",false]`},
			{"List[Float]", `[1.25,2]`},
			{"Dict[Text, Text]", `{"x":"s","y":2}`},
			{"Dict[Int, Text]", `{"x":"s"}`},
			{"Dict[Text,List[Int]]", `{"a":[1,2],"b":[1,false]}`},
			{"Dict[Text,Dict[Text,Float]]", `{"a":{"x":1.5,"y":2}}`},
			{"Dict[Text,Dict[Int,Int]]", `{"a":{"1":42}}`},
			{"List[Dict[Text,Int]]", `[{"start":1},{"end":false}]`},
			{"List[Dict[Text,Float]]", `[{"x":1.5},{"y":2}]`},
			{"List[Dict[Int,Int]]", `[{"1":2}]`},
			{"Tag", `{"__tag":"yes","__args":[42]}`},
			{"List[Tag]", `[{"n":2}]`},
			{"Text", `{"n":1}`},
			{"Record[n[Float]]", `{"n":1}`},
			{"Unknown", `{}`},
			{strings.Repeat("List[", 18) + "Int" + strings.Repeat("]", 18), strings.Repeat("[", 18) + "0" + strings.Repeat("]", 18)},
		} {
			value := parseJSON(tc.input)
			before := render(value, "compact")
			want, wantErr := jsonObservation(func() any { return m.guard(value, tc.typ) })
			got, gotErr := jsonObservation(func() any { return m.guardParameter(value, tc.typ) })
			if got != want || gotErr != wantErr || render(value, "compact") != before {
				t.Fatalf("rules %d %s %s: %q %q, want %q %q", rules, tc.typ, tc.input, got, gotErr, want, wantErr)
			}
		}
	}
	m.preview = true
	if m.canonicalParameter(parseJSON(`{"n":1}`), "Color", 16) ||
		m.canonicalParameter([]any{math.Inf(1)}, "List[Float]", 16) {
		t.Fatal("bypassed preview color or nonfinite Float check")
	}
}

func TestBorrowNestedDictionaries(t *testing.T) {
	m := &machine{}
	const typ = "Dict[Text, Dict[Text,Int]]"
	rows := parseJSON(`{"a":{"stock":3},"b":{}}`).(*object)
	if m.guardParameter(rows, typ) != rows {
		t.Fatal("canonical nested dictionaries copied")
	}
	if m.canonicalParameter(newObject(), "Dict[Text,Dict[Text,Int],Text]", 16) ||
		m.canonicalParameter(rows, typ, 2) {
		t.Fatal("borrowed despite invalid arity or depth limit")
	}
}

func TestBorrowListOfDictionaries(t *testing.T) {
	m := &machine{}
	const typ = "List[Dict[Text,Int]]"
	rows := parseJSON(`[{"start":0,"end":10},{"start":10,"end":20}]`).([]any)
	if got := m.guardParameter(rows, typ).([]any); &got[0] != &rows[0] {
		t.Fatal("canonical dictionaries copied")
	}
	if m.canonicalParameter(rows[:0], "List[Dict[Text,Int],Text]", 16) ||
		m.canonicalParameter(rows[:0], "List[Int,Text]", 16) || m.canonicalParameter(rows, typ, 2) {
		t.Fatal("borrowed despite invalid arity or depth limit")
	}
}

func TestRecordListChecksEveryValueAndLayout(t *testing.T) {
	m := &machine{records: map[string][]field{
		"Item": {{"id", "Int"}, {"name", "Text"}, {"open", "Bool"}, {"price", "Float"}, {"tags", "List[Text]"}},
	}}
	keys := []string{"id", "name", "open", "price", "tags"}
	row := newTypedObject(keys)
	for i, v := range []any{integer(42), "å🐝", true, 1.5, []any{"sale"}} {
		row.setTyped(i, v)
	}
	const typ = "List[Item]"
	second := row.copy()
	pair := []any{row, second}
	if &row.keys[0] != &second.keys[0] || !m.canonicalParameter(pair, typ, 16) ||
		m.canonicalParameter(pair, typ, 2) {
		t.Fatal("shared key layout or depth limit lost")
	}
	for i, bad := range []any{false, integer(1), "true", integer(2), []any{"sale", false}} {
		second.setTyped(i, bad)
		if m.canonicalParameter(pair, typ, 16) {
			t.Fatalf("borrowed invalid cell %s in row two", keys[i])
		}
		second.setTyped(i, row.value(i))
	}
	reordered := newTypedObject([]string{"name", "id", "open", "price", "tags"})
	for _, key := range keys {
		value, _ := row.lookup(key)
		reordered.set(key, value)
	}
	for _, rules := range []int{1, 2} {
		m.rules = rules
		for _, tail := range []any{
			reordered, nil, newObject(),
			parseJSON(`{"id":7,"name":"x","open":true,"price":2.5,"tags":[]}`),
			parseJSON(`{"id":7,"name":"x","open":true,"price":2.5,"tags":[1]}`),
		} {
			list := []any{row, second, tail}
			want, diag := jsonObservation(func() any { return m.guard(list, typ) })
			got, err := jsonObservation(func() any { return m.guardParameter(list, typ) })
			if got != want || err != diag {
				t.Fatalf("got %q / %q, want %q / %q", got, err, want, diag)
			}
		}
	}
}

func BenchmarkRecordListGuard(b *testing.B) {
	m := &machine{records: map[string][]field{
		"Item": {{"id", "Int"}, {"name", "Text"}, {"open", "Bool"}},
	}}
	keys := []string{"id", "name", "open"}
	rows := make([]any, 32)
	for i := range rows {
		row := newTypedObject(keys)
		row.setTyped(0, integer(i))
		row.setTyped(1, "book")
		row.setTyped(2, i%2 == 0)
		rows[i] = row
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		if !m.canonicalParameter(rows, "List[Item]", 16) {
			b.Fatal("not canonical")
		}
	}
}
