package main

import "testing"

func typedJSONTestMachine() *machine {
	return &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Int"}, {Name: "status", Type: "Text"}},
	}}
}

func jsonObservation(run func() any) (out, diagnostic string) {
	defer func() {
		if p := recover(); p != nil {
			if f, ok := p.(fault); ok {
				diagnostic = f.msg
			} else {
				panic(p)
			}
		}
	}()
	return render(run(), "compact"), ""
}

func assertTypedJSONMatches(t *testing.T, m *machine, input string) {
	t.Helper()
	got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Entry]") })
	want, wantErr := jsonObservation(func() any { return m.guard(parseJSON(input), "List[Entry]") })
	if got != want || gotErr != wantErr {
		t.Errorf("input %q: got %q / %q, wanted %q / %q", input, got, gotErr, want, wantErr)
	}
}

func TestOrderedTypedJSONFastAndFallback(t *testing.T) {
	m := typedJSONTestMachine()
	cases := []struct {
		input string
		fast  bool
	}{
		{`[]`, true},
		{" \t[ { \"amount\" : -9223372036854775808, \"status\":\"pågår🐝\"} ]\r\n", true},
		{`[{"amount":9223372036854775807,"status":"settled"},{"amount":-0,"status":"pending"}]`, true},
		{`[{"amount":9223372036854775808,"status":"settled"}]`, false},
		{`[{"status":"settled","amount":42}]`, false},
		{`[{"amount":11,"amount":42,"status":"settled"}]`, false},
		{`[{"amount":1,"status":"settled","extra":0}]`, false},
		{`[{"amount":0,"status":"p\u0065nding"}]`, false},
		{`[{"amount":true,"status":"pending"}]`, false},
		{`[{"amount":1.0,"status":"settled"}]`, false},
		{`[{"amount":1e1,"status":"settled"}]`, false},
		{`[{"amount":01,"status":"settled"}]`, false},
		{`[{"amount":1}]`, false},
		{`[{"amount":1,"status":"settled"},]`, false},
		{`[] []`, false},
		{`[`, false},
		{"[{\"amount\":1,\"status\":\"\xff\"}]", false},
	}
	for _, c := range cases {
		if _, _, ok := m.scanOrderedJSONRecords(c.input, "List[Entry]"); ok != c.fast {
			t.Errorf("unexpected fast-path eligibility for %q", c.input)
		}
		assertTypedJSONMatches(t, m, c.input)
	}
}

func FuzzOrderedTypedJSON(f *testing.F) {
	for _, seed := range []string{
		`[{"amount":0,"status":"settled"}]`, `[]`,
		`[{"status":"pågår🐝","amount":0}]`, `[{"amount":1,"status":"\u0061"}]`,
		`[{"amount":7,"status":"settled"},{"status":"pending","amount":42}]`,
		`[{"amount":7,"status":"settled"},]`,
	} {
		f.Add(seed)
	}
	m := typedJSONTestMachine()
	f.Fuzz(func(t *testing.T, input string) {
		assertTypedJSONMatches(t, m, input)
	})
}

func TestOrderedTypedJSONResumesWithCanonicalSuffix(t *testing.T) {
	m := typedJSONTestMachine()
	const first = `[{"amount":7,"status":"settled"},`
	for _, tail := range []string{
		`{"status":"pending","amount":42}]`,
		`{"amount":11,"amount":42,"status":"settled"}]`,
		`{"amount":9223372036854775808,"status":"escaped text"}]`,
		`{"amount":"wrong type","status":"pending"},`,
		`{"amount":"wrong type","status":"pending"}]`,
		`{"status":"pending","amount":42}] []`,
		`]`,
	} {
		input := first + tail
		rows, suffix, complete := m.scanOrderedJSONRecords(input, "List[Entry]")
		if complete || len(rows) != 1 || suffix != tail {
			t.Errorf("wrong continuation for %q: rows=%d suffix=%q complete=%t", input, len(rows), suffix, complete)
		}
		assertTypedJSONMatches(t, m, input)
	}
}
