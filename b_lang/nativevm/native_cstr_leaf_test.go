package main

import (
	"strings"
	"testing"
)

func testNativeCStringLeaf() *stmt {
	arg := &expr{Op: "name", Type: "Text", Value: "text"}
	body := &expr{Op: "native_cabi_v1", Type: "Int", Value: "digest:symbol:i32_cstr", Operands: []*expr{arg}}
	return &stmt{Op: "fn", Name: "predicate", Type: "Int", Parameters: []field{{Name: "text", Type: "Text"}}, Expression: body}
}

func TestNativeCStringLeafRequiresExactForwarding(t *testing.T) {
	if !isNativeCStringLeaf(testNativeCStringLeaf()) {
		t.Fatal("plain native predicate was not recognized")
	}
	cases := []func(*stmt){
		func(f *stmt) { f.Requires = &expr{} },
		func(f *stmt) { f.Ensures = &expr{} },
		func(f *stmt) { f.Expression.Operands[0].Value = "different" },
		func(f *stmt) { f.Expression.Operands[0].Op = "literal" },
		func(f *stmt) { f.Expression.Value = "digest:symbol:u64_text" },
		func(f *stmt) { f.Parameters[0].Type = "Any" },
	}
	for i, edit := range cases {
		f := testNativeCStringLeaf()
		edit(f)
		if isNativeCStringLeaf(f) {
			t.Fatalf("case %d unexpectedly skipped a function frame", i)
		}
	}
}

func TestNativeCStringCallKeepsTypeAndContractFailures(t *testing.T) {
	for _, c := range []struct {
		name, diagnostic string
		param            any
		contract         bool
	}{
		{"wrong text type", "expected Text", integer(1), false},
		{"failed precondition", "Precondition", "some text", true},
	} {
		t.Run(c.name, func(t *testing.T) {
			leaf := testNativeCStringLeaf()
			if c.contract {
				leaf.Requires = &expr{Op: "literal", Type: "Bool", Value: false}
			}
			link := *testNativeCStringLeaf()
			link.Expression = nil
			owner := &machine{guardParameters: true, global: (&scope{}).child()}
			caller := &machine{preview: true, guardParameters: true, global: (&scope{}).child(),
				links: map[string]boundFunction{link.Name: {owner, leaf}}}
			defer func() {
				got, _ := recover().(fault)
				if !strings.Contains(got.msg, c.diagnostic) {
					t.Fatalf("diagnostic %q, want %q", got.msg, c.diagnostic)
				}
			}()
			caller.call(&link, []any{c.param})
		})
	}
}
