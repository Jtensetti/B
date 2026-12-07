package main

import (
	"math"
	"strings"
	"testing"
)

func testNativeFloatLeaf() *stmt {
	p := []field{{Name: "x", Type: "Float"}, {Name: "y", Type: "Float"}}
	f := &stmt{Op: "fn", Name: "distance", Type: "Float", Parameters: p}
	x := &expr{Op: "name", Type: "Float", Value: "x"}
	y := &expr{Op: "name", Type: "Float", Value: "y"}
	f.Expression = &expr{Op: "native_cabi_v1", Type: "Float", Value: "digest:hypot:f64", Operands: []*expr{x, y}}
	return f
}

func TestNativeFloatLeafRequiresOrderedForwarding(t *testing.T) {
	if !isNativeFloatLeaf(testNativeFloatLeaf()) {
		t.Fatal("ordinary f64 leaf rejected")
	}
	for i, edit := range []func(*stmt){
		func(f *stmt) { f.Requires = &expr{} },
		func(f *stmt) { f.Ensures = &expr{} },
		func(f *stmt) {
			f.Expression.Operands[0], f.Expression.Operands[1] = f.Expression.Operands[1], f.Expression.Operands[0]
		},
		func(f *stmt) { f.Parameters[1].Type = "Int" },
		func(f *stmt) {
			f.Parameters[1].Name = f.Parameters[0].Name
			f.Expression.Operands[1].Value = f.Parameters[0].Name
		},
		func(f *stmt) { f.Expression.Value = "digest:hypot:f64_f64_i32" },
		func(f *stmt) { f.Expression.Operands[1].Op = "literal" },
	} {
		f := testNativeFloatLeaf()
		edit(f)
		if isNativeFloatLeaf(f) {
			t.Fatalf("invalid shape %d accepted", i)
		}
	}
}

func TestNativeFloatCallStillChecksParametersAndContracts(t *testing.T) {
	for _, v := range []struct {
		name, diagnostic string
		args             []any
		requires         bool
	}{
		{"bad second type", "expected Float", []any{3.0, "4"}, false},
		{"non-finite value", "expected Float", []any{math.Inf(1), 4.0}, false},
		{"requires", "Precondition", []any{3.0, 4.0}, true},
	} {
		t.Run(v.name, func(t *testing.T) {
			leaf := testNativeFloatLeaf()
			if v.requires {
				leaf.Requires = &expr{Op: "literal", Type: "Bool", Value: false}
			}
			link := *testNativeFloatLeaf()
			link.Expression = nil
			callee := &machine{rules: 1, guardParameters: true, global: (&scope{}).child()}
			caller := &machine{rules: 2, preview: true, guardParameters: true, global: (&scope{}).child(),
				links: map[string]boundFunction{link.Name: {callee, leaf}}}
			defer func() {
				got, _ := recover().(fault)
				if !strings.Contains(got.msg, v.diagnostic) {
					t.Fatalf("diagnostic %q, want %q", got.msg, v.diagnostic)
				}
			}()
			caller.call(&link, v.args)
		})
	}
}
