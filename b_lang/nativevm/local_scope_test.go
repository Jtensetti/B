package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestLocalScopesAcrossRecursiveCallsAndComprehensions(t *testing.T) {
	const source = `fn descend(n: Int) -> Int =
    let keep = n
    if n == 0 then 0 else descend(n-1) + keep
fn wide(a: Int, b: Int, c: Int, d: Int, e: Int) -> Int pure ensures result == a + e = a + e
fn checked(x: Int) -> Int pure requires x > 0 ensures result == x + 1 = x + 1
print descend(100)
print [wide(i,2,3,4,checked(i)) for i in [1,2,3]]
print [[x+y for y in [10,20] where y > x] for x in [1,15]]
print stitch([k+v for k,v in {"a":"x","b":"y","c":"z"} where k != "b"], ",")
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		p, links := compileSource("scopes.bee", source, edition, nil)
		attach(p, nil, links)
		raw, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		var out bytes.Buffer
		execute(loadProgram(raw), strings.NewReader(""), &out)
		if got := out.String(); got != "5050\n[3, 5, 7]\n[[11, 21], [35]]\nax,cz\n" {
			t.Fatalf("%s: wrong bindings: %q", edition, got)
		}
	}
}

func TestLocalScopeRebindingAndMetering(t *testing.T) {
	m := machine{preview: true, global: (&scope{}).child()}
	stored := &storedOctets{raw: []byte{5}}
	m.global.values["x"] = stored
	x := &expr{Op: "name", Value: "x", Type: "List[Int]"}
	inner := &expr{Op: "let_expr", Value: "x", Operands: []*expr{{Op: "literal", Value: nil}, x}}
	if got := m.eval(inner, m.global); got != nil {
		t.Fatal("nil binding did not shadow global")
	}
	inner.Operands[0].Value = []any{true, false}
	inner.Operands[1] = &expr{Op: "core", Value: "len", Operands: []*expr{x}}
	if !equal(m.eval(inner, m.global), integer(2)) || stored.boxed != nil {
		t.Fatal("stored input used despite lexical shadow")
	}
	budget := 3
	m.work = &budget
	_, diagnostic := jsonObservation(func() any { return m.eval(inner, m.global) })
	if !strings.Contains(diagnostic, "E_LIMIT") {
		t.Fatalf("missed work limit: %s", diagnostic)
	}
	budget = 4
	if !equal(m.eval(inner, m.global), integer(2)) || budget != 0 || m.global.raw("x") != stored {
		t.Fatal("failed evaluation leaked a binding or changed work accounting")
	}
}

func TestLocalScopeCallReusesClearedSlots(t *testing.T) {
	m := machine{global: (&scope{}).child()}
	m.global.values["f"] = &stmt{Op: "fn", Name: "f", Parameters: []field{{Name: "x"}},
		Expression: &expr{Op: "bind", Value: "x", Operands: []*expr{
			{Op: "name", Value: "x"}, {Op: "name", Value: "x"},
		}}}
	call := &expr{Op: "call", Operands: []*expr{
		{Op: "name", Value: "f"}, {Op: "literal", Value: "input"},
	}}
	n := testing.AllocsPerRun(100, func() {
		if m.eval(call, m.global) != "input" {
			t.Fatal("wrong shadowed argument")
		}
	})
	if n != 0 {
		t.Fatalf("small call and bind used %.0f heap allocations", n)
	}
	for _, s := range m.freeScopes {
		if s.parent != nil || len(s.slots) != 0 {
			t.Fatal("retained parent or bindings")
		}
		for _, slot := range s.slots[:cap(s.slots)] {
			if slot.value != nil || slot.name != "" {
				t.Fatal("retained argument")
			}
		}
	}
}
