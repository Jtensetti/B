package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"io"
	"strings"
)

// A consumer owns these examples. Check providers in isolation before writing
// a program; the application's statements and standard input are never touched.
func checkProviderCases(raw []byte, libs map[string]*program) {
	var rows map[string][]struct {
		Args   json.RawMessage `json:"args"`
		Output json.RawMessage `json:"output"`
	}
	if err := json.Unmarshal(raw, &rows); err != nil || len(rows) == 0 {
		fail("E_API_CONTRACT: expected operations and examples")
	}
	machines := map[string]*machine{}
	for _, path := range sortedModuleNames(rows) {
		alias, member, ok := strings.Cut(path, ".")
		lib := libs[alias]
		if !ok || lib == nil || functionIn(lib, member) == nil {
			fail("E_API_SIGNATURE: missing operation %s", path)
		}
		if len(rows[path]) == 0 {
			fail("E_API_CONTRACT: no examples for %s", path)
		}
		if machines[alias] == nil {
			machines[alias] = instantiate(lib, bufio.NewReader(strings.NewReader("")), io.Discard)
		}
		m := machines[alias]
		fn := functionIn(lib, member)
		for _, row := range rows[path] {
			a := bytes.TrimSpace(row.Args)
			if len(a) == 0 || a[0] != '[' || len(row.Output) == 0 {
				fail("E_API_CONTRACT: invalid example for %s", path)
			}
			args := parseJSON(string(a)).([]any)
			expected := parseJSON(string(row.Output))
			got := m.call(fn, args)
			if !equal(got, expected) {
				fail("E_API_BEHAVIOR: %s on %s: expected %s, observed %s", path, a, row.Output, render(got, "compact"))
			}
		}
	}
}
