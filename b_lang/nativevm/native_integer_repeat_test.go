//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"math/big"
	"strings"
	"testing"
)

// Provider lookup must not even be attempted until the planner has a
// direct unmetered call and valid invariant scalar arguments.
func TestRepeatedIntegerPlanning(t *testing.T) {
	for _, tc := range []struct {
		name   string
		mutate func(*machine, *expr)
	}{
		{"metered", func(m *machine, e *expr) { m.work = new(int) }},
		{"old edition", func(m *machine, e *expr) { m.preview = false }},
		{"dependent", func(m *machine, e *expr) { e.Operands[1] = &expr{Op: "name", Value: "i"} }},
		{"shadow", func(m *machine, e *expr) { e.Operands[0].Value = "i" }},
		{"read", func(m *machine, e *expr) { e.Operands[2] = &expr{Op: "core", Value: "read_line"} }},
		{"guard", func(m *machine, e *expr) {
			e.Operands[1] = &expr{Op: "guard", Type: "Int", Operands: []*expr{e.Operands[1]}}
		}},
		{"contract", func(m *machine, e *expr) { m.links["link"].function.Requires = &expr{Op: "literal", Value: true} }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			m, l, _ := integerFixture()
			s := (&scope{}).child()
			s.values["link"] = l
			e := &expr{Op: "call", Type: "Int", Operands: []*expr{{Op: "name", Value: "link"}, {Op: "literal", Value: big.NewInt(9)}, {Op: "name", Value: "unbound"}}}
			tc.mutate(m, e)
			if got := m.repeatedIntegerSum(e, s, "i", 10); got != nil {
				t.Fatal(got)
			}
		})
	}
}

func TestRepeatedIntegerGuardOrder(t *testing.T) {
	m, l, _ := integerFixture()
	s := (&scope{}).child()
	s.values["link"] = l
	e := &expr{Op: "call", Type: "Int", Operands: []*expr{{Op: "name", Value: "link"}, {Op: "literal", Value: "invalid"}, {Op: "name", Value: "unbound"}}}
	defer func() {
		f, _ := recover().(fault)
		if !strings.Contains(f.msg, "E_NAME") {
			t.Fatal(f.msg)
		}
	}()
	m.repeatedIntegerSum(e, s, "i", 3)
}
