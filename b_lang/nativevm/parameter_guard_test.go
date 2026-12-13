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
