package main

import (
	"bytes"
	"encoding/json"
	"math"
	"strings"
	"testing"
)

func TestCoreValues(t *testing.T) {
	huge := number(json.Number("9007199254740993"))
	cases := []struct{ name, got, want string }{
		{"integer precision", render(arithmetic("add", huge, integer(1)), "print"), "9007199254740994"},
		{"negative modulus", render(arithmetic("mod", integer(-5), integer(3)), "print"), "1"},
		{"negative zero", floatText(math.Copysign(0, -1)), "-0.0"},
		{"decimal rounding", floatText(roundPlaces(2.675, integer(2)).(float64)), "2.67"},
		{"cancellation", floatText(total([]any{1e16, 1.0, -1e16}).(float64)), "1.0"},
		{"case expansion", bCase("Straße", true), "STRASSE"},
		{"contextual sigma", bCase("ΟΣ ΟΣΑ", false), "ος οσα"},
		{"json insertion order", render(parseJSON(`{"q":1,"a":2,"q":3}`), "compact"), `{"q":3,"a":2}`},
	}
	for _, c := range cases {
		if c.got != c.want {
			t.Errorf("%s: got %q, want %q", c.name, c.got, c.want)
		}
	}
	if equal(huge, 9007199254740992.0) {
		t.Fatal("rounded Float unexpectedly equal to distinct Int")
	}
}
func TestLazyEvaluation(t *testing.T) {
	// The unused branch contains a dynamic division by zero.
	raw := []byte(`{"schema":"bir","version":2,"statements":[{"op":"print","expression":{"op":"coalesce","operands":[{"op":"literal","value":42},{"op":"div","operands":[{"op":"literal","value":1},{"op":"literal","value":0}]}]}}]}`)
	var out bytes.Buffer
	execute(loadProgram(raw), strings.NewReader(""), &out)
	if out.String() != "42\n" {
		t.Fatal(out.String())
	}
}

func TestOwnedJSONGuardKeepsRecordSemantics(t *testing.T) {
	for _, rules := range []int{1, 2} {
		m := machine{
			rules: rules,
			records: map[string][]field{
				"Entry": {{Name: "amount", Type: "Float"}, {Name: "note", Type: "Option[Text]"}},
			},
		}
		for _, text := range []string{
			`[{"amount":3,"note":null}]`,
			`[{"amount":3,"note":"bee","amount":7}]`,
			`[{"note":"bee","amount":3}]`,
			`[{"amount":3,"extra":2}]`,
			`[]`,
		} {
			got := render(m.guardOwnedJSON(parseJSON(text), "List[Entry]"), "compact")
			want := render(m.guard(parseJSON(text), "List[Entry]"), "compact")
			if got != want {
				t.Errorf("rules %d input %s: got %s want %s", rules, text, got, want)
			}
		}
	}
}

func TestOrdinaryRecordGuardDoesNotMutateSharedInput(t *testing.T) {
	m := machine{
		rules: 1,
		records: map[string][]field{
			"Entry": {{Name: "amount", Type: "Float"}},
		},
	}
	input := parseJSON(`[{"amount":3}]`)
	result := m.guard(input, "List[Entry]")
	if render(input, "compact") != `[{"amount":3}]` || render(result, "compact") != `[{"amount":3.0}]` {
		t.Fatal("ordinary guard failed to preserve the original value or widen the result")
	}
}

func TestGuardedSmallRecordSharesSchemaNotValues(t *testing.T) {
	m := machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Float"}, {Name: "note", Type: "Option[Text]"}},
	}}
	input := newTypedObject([]string{"amount", "note"})
	input.setTyped(0, integer(3))
	input.setTyped(1, "original")
	checked := m.guard(input, "Entry").(*object)
	if input == checked || checked.small == nil || checked.data != nil ||
		render(input, "compact") != `{"amount":3,"note":"original"}` ||
		render(checked, "compact") != `{"amount":3.0,"note":"original"}` {
		t.Fatal("ordinary check must copy fields into small slots and still widen Int")
	}
	checked.set("note", "new")
	checked.set("extra", "more")
	if render(input, "compact") != `{"amount":3,"note":"original"}` ||
		render(checked, "compact") != `{"amount":3.0,"note":"new","extra":"more"}` {
		t.Fatal("updating the checked value changed its source or key order")
	}
	owned := m.guardOwnedJSON(input, "Entry").(*object)
	if owned != input || owned.small == nil || owned.data != nil ||
		render(owned, "compact") != `{"amount":3.0,"note":"original"}` {
		t.Fatal("owned check must preserve slots and validate")
	}
	unordered := parseJSON(`{"note":"again","amount":7,"extra":42}`)
	if got := render(m.guard(unordered, "Entry"), "compact"); got != `{"amount":7.0,"note":"again"}` {
		t.Fatalf("reorder and filter: got %s", got)
	}
	withMissing := parseJSON(`{"amount":8}`)
	if got := render(m.guard(withMissing, "Entry"), "compact"); got != `{"amount":8.0,"note":null}` {
		t.Fatalf("optional field should default to null: got %s", got)
	}
}
