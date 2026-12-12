package main

import (
	"math/big"
	"strings"
	"testing"
)

func integerFixture() (*machine, *stmt, *stmt) {
	params := []field{{Name: "seed", Type: "Int"}, {Name: "data", Type: "Text"}}
	x := &expr{Op: "name", Type: "Int", Value: "seed"}
	y := &expr{Op: "name", Type: "Text", Value: "data"}
	body := &expr{Op: "native_cabi_v1", Type: "Int", Value: "hash:symbol:u64_text", Operands: []*expr{x, y}}
	leaf := &stmt{Op: "fn", Type: "Int", Name: "fn", Expression: body, Parameters: params}
	link := &stmt{Op: "fn", Type: "Int", Name: "link", Parameters: append([]field{}, params...)}
	owner := &machine{guardParameters: true}
	m := &machine{preview: true, guardParameters: true, links: map[string]boundFunction{"link": {owner, leaf}}}
	return m, link, leaf
}

func TestIntegerNativeForwarding(t *testing.T) {
	m, link, leaf := integerFixture()
	if owner, b := m.integerLeaf(link, 2); owner != m.links["link"].owner || b != leaf.Expression {
		t.Fatal("link")
	}
	if owner, b := m.integerLeaf(leaf, 2); owner != m || b != leaf.Expression {
		t.Fatal("direct")
	}
	for i, mutate := range []func(*machine, *stmt, *stmt){
		func(m *machine, l, f *stmt) { m.preview = false },
		func(m *machine, l, f *stmt) { m.work = new(int) },
		func(m *machine, l, f *stmt) { m.links["link"].owner.work = new(int) },
		func(m *machine, l, f *stmt) { m.links["link"].owner.links = map[string]boundFunction{"fn": {m, l}} },
		func(m *machine, l, f *stmt) { l.Requires = &expr{} },
		func(m *machine, l, f *stmt) { f.Ensures = &expr{} },
		func(m *machine, l, f *stmt) { f.Expression.Operands[0].Value = "other" },
		func(m *machine, l, f *stmt) { l.Parameters[0].Type = "Float" },
		func(m *machine, l, f *stmt) { f.Expression.Value = "hash:symbol:i32" },
		func(m *machine, l, f *stmt) { f.Expression.Operands[1].Op = "literal" },
		func(m *machine, l, f *stmt) { f.Parameters[1].Name = "seed"; f.Expression.Operands[1].Value = "seed" },
	} {
		m, l, f := integerFixture()
		mutate(m, l, f)
		if _, b := m.integerLeaf(l, 2); b != nil {
			t.Fatal("accepted", i)
		}
	}
}

func TestIntegerNativeEvaluationOrder(t *testing.T) {
	for _, tc := range []struct {
		first any
		last  *expr
		want  string
	}{
		{"bad", &expr{Op: "name", Value: "missing"}, "E_NAME"},
		{"bad", &expr{Op: "literal", Value: "text"}, "expected Int"},
		{big.NewInt(3), &expr{Op: "literal", Value: true}, "expected Text"},
	} {
		m, l, _ := integerFixture()
		scope := (&scope{}).child()
		scope.values["link"] = l
		e := &expr{Op: "call", Operands: []*expr{{Op: "name", Value: "link"}, {Op: "literal", Value: tc.first}, tc.last}}
		func() {
			defer func() {
				f, _ := recover().(fault)
				if !strings.Contains(f.msg, tc.want) {
					t.Fatalf("got %q want %q", f.msg, tc.want)
				}
			}()
			m.eval(e, scope)
		}()
	}
}
