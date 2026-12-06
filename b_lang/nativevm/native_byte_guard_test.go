package main

import "testing"

func TestReadOnlyNativeByteGuardPreservesTypeErrors(t *testing.T) {
	m := machine{}
	for _, in := range []any{"not a list", []any{integer(0), "bad"}, []any{integer(256), "bad"}} {
		_, old := jsonObservation(func() any { return m.guard(in, "List[Int]") })
		_, next := jsonObservation(func() any { m.checkReadOnlyIntList(in); return nil })
		if old == "" || old != next {
			t.Fatalf("diagnostic mismatch: %q, %q", old, next)
		}
	}
	data := []any{integer(0), integer(255), integer(256)}
	// Numeric type checks deliberately leave range enforcement to the ABI.
	m.checkReadOnlyIntList(data)
	if data[2].(interface{ String() string }).String() != "256" {
		t.Fatal("read-only validation mutated the input")
	}
}

func TestReadOnlyNativeByteGuardRequiresDirectUncontractedLeaf(t *testing.T) {
	pair := []field{{Name: "seed", Type: "Int"}, {Name: "data", Type: "List[Int]"}}
	args := []*expr{{Op: "name", Type: "Int", Value: "seed"}, {Op: "name", Type: "List[Int]", Value: "data"}}
	fn := &stmt{Op: "fn", Type: "Int", Parameters: pair, Expression: &expr{
		Op: "native_cabi_v1", Type: "Int", Value: "digest:symbol:u64_bytes", Operands: args,
	}}
	if !isNativeByteLeaf(fn) {
		t.Fatal("direct byte ABI should be recognized")
	}
	fn.Ensures = &expr{Op: "literal", Value: true}
	if isNativeByteLeaf(fn) {
		t.Fatal("a function with a contract cannot skip a parameter copy")
	}
	fn.Ensures = nil
	args[1].Value = "different"
	if isNativeByteLeaf(fn) {
		t.Fatal("different operand prevents read-only forwarding")
	}
}
