package main

import (
	"bufio"
	"encoding/json"
	"strings"
	"testing"
)

// Use ordinary serialized programs and the metered interpreter as an oracle.
// Supply both typed and dynamic rows, including missing fields a stored
// program might reach at a dynamic boundary.
func TestRowProjectionMatchesMetered(t *testing.T) {
	source := `record Session { duration: Int, zone: Text }
let events: List[Session] = read_json(read_input())
let matched = [x.duration for x in events where x.zone == "east" and x.duration >= 5]
let counted = tally([x.duration for x in events where x.zone == "east"])
let elapsed = total([x.duration for x in events where x.zone == "east"])
let stats = summarize x in events {
  east: count where x.zone == "east"
  elapsed: sum x.duration where x.zone == "east"
  shifted: sum x.duration + 1 where x.zone == "east"
  other: count where x.zone != "east" or x.duration > 500
}
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		p, _ := compileSource("events.bee", source, edition, nil)
		raw, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		p = loadProgram(raw)
		first := newTypedObject([]string{"zone", "duration"})
		first.setTyped(0, "east")
		first.setTyped(1, number(json.Number("123456789012345678901234567890")))
		for _, tc := range []struct {
			input   string
			missing bool
		}{
			{`[]`, false},
			{`[{"zone":"west"},{"duration":9,"zone":"east"},{"duration":2,"zone":"east"}]`, false},
			{`[{"zone":"east","duration":5.5},{"zone":"east","duration":6}]`, false},
			{`[{"zone":"west"},{"zone":"east"}]`, true},
			{`[{"duration":10}]`, true},
		} {
			s := (&scope{}).child()
			rows := parseJSON(tc.input).([]any)
			if len(rows) > 0 {
				rows = append([]any{first}, rows...)
			}
			s.values["events"] = rows
			for _, st := range p.Statements {
				if st.Op != "let" || st.Name == "events" {
					continue
				}
				run := func(work *int) (string, string) {
					m := &machine{work: work, preview: edition == "0.39-preview", rules: p.Rules}
					return jsonObservation(func() any { return m.eval(st.Expression, s) })
				}
				work := 5000
				got, diag := run(nil)
				want, wantDiag := run(&work)
				if got != want || diag != wantDiag || (tc.missing && !strings.Contains(diag, "missing field")) || (!tc.missing && diag != "") {
					t.Fatalf("%s %s %s: got %q %q, metered %q %q", edition, st.Name, tc.input, got, diag, want, wantDiag)
				}
			}
		}
	}
}

func TestRowFieldRequiresDirectBoundName(t *testing.T) {
	ref := &expr{Op: "name", Value: "event"}
	field := &expr{Op: "field", Value: "zone", Operands: []*expr{ref}}
	plan := planRowField(field, "event")
	row := newObject()
	if !plan.valid || planRowField(field, "other").valid {
		t.Fatal("wrong binder")
	}
	if _, ok := plan.read(row); ok {
		t.Fatal("missing field accepted")
	}
	row.set("zone", nil)
	if value, ok := plan.read(row); !ok || value != nil {
		t.Fatal("null field lost")
	}
	ref.Op = "call"
	if planRowField(field, "event").valid {
		t.Fatal("call must be evaluated")
	}
}

func TestRowFilterPreservesEffectsAndBudget(t *testing.T) {
	env := (&scope{}).child()
	env.values["events"] = parseJSON(`[{"zone":"west"},{"zone":"east"},{"zone":"east"}]`)
	zone := &expr{Op: "record_field", Value: "zone", Type: "Text", Operands: []*expr{{Op: "name", Value: "event"}}}
	guard := &expr{Op: "cmp", Value: "==", Operands: []*expr{zone, {Op: "literal", Value: "east"}}}
	list := &expr{Op: "list_comp", Value: "event", Operands: []*expr{
		{Op: "name", Value: "events"},
		{Op: "core", Value: "read_line"},
		guard,
	}}
	m := &machine{in: bufio.NewReader(strings.NewReader("first\nsecond\nthird\n"))}
	if n := m.visitEach(list, env, true, false); !equal(n, integer(2)) || m.word("read_line", nil) != "third" {
		t.Fatal("tally must evaluate the body once per selected row")
	}
	list.Operands[1] = zone
	work := 4
	m.work = &work
	_, diag := jsonObservation(func() any { return m.eval(list, env) })
	if !strings.Contains(diag, "E_LIMIT") {
		t.Fatalf("metered evaluation skipped work: %s", diag)
	}
}

func TestRepeatedRowFilter(t *testing.T) {
	program, _ := compileSource("zones.bee", `record Event { zone: Text, duration: Int }
let events: List[Event] = read_json(read_input())
let count = tally([x for x in events where x.zone == "east" and x.duration >= 5])
`, "0.38", nil)
	raw, err := json.Marshal(program)
	if err != nil {
		t.Fatal(err)
	}
	program = loadProgram(raw)
	filter := program.Statements[len(program.Statements)-1].Expression
	s := (&scope{}).child()
	m := &machine{rules: program.Rules}
	first := newTypedObject([]string{"zone", "duration"})
	first.setTyped(0, "east")
	first.setTyped(1, integer(5))
	s.values["events"] = []any{first}
	want := m.computedInteger(1)
	if allocs := testing.AllocsPerRun(100, func() {
		if m.eval(filter, s) != want {
			t.Fatal("expected one matching row")
		}
	}); allocs != 0 {
		t.Fatalf("warm filter allocated %.1f objects per call", allocs)
	}

	second := newTypedObject([]string{"duration", "zone"})
	second.setTyped(0, integer(4))
	second.setTyped(1, "east")
	for _, rows := range [][]any{{second}, {first, second}, {parseJSON(`{"zone":"west"}`)}, {parseJSON(`{"zone":"east"}`)}} {
		s.values["events"] = rows
		got, diag := jsonObservation(func() any { return m.eval(filter, s) })
		work := 500
		m.work = &work
		expected, err := jsonObservation(func() any { return m.eval(filter, s) })
		m.work = nil
		if got != expected || diag != err {
			t.Fatalf("warm filter %q %q, metered %q %q", got, diag, expected, err)
		}
	}
}
