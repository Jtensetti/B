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

func TestInlineNativeBytesRequiresDirectBuiltinAndUncontractedLeaf(t *testing.T) {
	fields := []field{{Name: "seed", Type: "Int"}, {Name: "payload", Type: "List[Int]"}}
	leaf := &stmt{Op: "fn", Name: "leaf", Type: "Int", Parameters: fields, Expression: &expr{
		Op: "native_cabi_v1", Type: "Int", Value: "digest:symbol:u64_bytes", Operands: []*expr{
			{Op: "name", Value: "seed", Type: "Int"},
			{Op: "name", Value: "payload", Type: "List[Int]"},
		},
	}}
	m := &machine{guardParameters: true}
	owner := &machine{guardParameters: true}
	operands := []*expr{nil, nil, {Op: "core", Value: "stdin_bytes", Type: "List[Int]"}}
	if got, _ := m.inlineNativeByteLeaf(leaf, operands); got != m {
		t.Fatal("direct native leaf should accept the inline builtin")
	}
	wrapper := &stmt{Op: "fn", Name: "wrapper", Type: "Int", Parameters: fields}
	m.links = map[string]boundFunction{"wrapper": {owner, leaf}}
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != owner {
		t.Fatal("checked one-hop wrapper should not box the builtin's bytes")
	}
	work := 10
	owner.work = &work
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != nil {
		t.Fatal("scalar work accounting must not be bypassed")
	}
	owner.work = nil
	owner.links = map[string]boundFunction{"leaf": {m, wrapper}}
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != nil {
		t.Fatal("forwarded target cannot use the inline path")
	}
	owner.links = nil
	leaf.Ensures = &expr{Op: "literal", Value: true}
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != nil {
		t.Fatal("contracted target cannot use the inline path")
	}
	leaf.Ensures = nil
	operands[2] = &expr{Op: "name", Value: "stdin_bytes", Type: "List[Int]"}
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != nil {
		t.Fatal("stored or user-defined values must use ordinary list guards")
	}
}

func TestSizeBufferInlineRequiresMatchingLinkShape(t *testing.T) {
	fields := []field{{Name: "payload", Type: "List[Int]"}}
	leaf := &stmt{Op: "fn", Name: "leaf", Type: "Int", Parameters: fields, Expression: &expr{
		Op: "native_cabi_v1", Type: "Int", Value: "digest:symbol:size_bytes", Operands: []*expr{
			{Op: "name", Value: "payload", Type: "List[Int]"},
		},
	}}
	m := &machine{guardParameters: true}
	owner := &machine{guardParameters: true}
	operands := []*expr{nil, {Op: "core", Value: "stdin_bytes", Type: "List[Int]"}}
	if got, _ := m.inlineNativeByteLeaf(leaf, operands); got != m {
		t.Fatal("single-buffer byte ABI should accept the inline builtin")
	}
	wrapper := &stmt{Op: "fn", Name: "wrap", Type: "Int", Parameters: fields}
	m.links = map[string]boundFunction{"wrap": {owner, leaf}}
	if got, _ := m.inlineNativeByteLeaf(wrapper, operands); got != owner {
		t.Fatal("single-buffer ABI should accept a matching link")
	}
	wrapper.Parameters = append([]field{{Name: "seed", Type: "Int"}}, fields...)
	if got, _ := m.inlineNativeByteLeaf(wrapper, append([]*expr{nil}, operands...)); got != nil {
		t.Fatal("a mismatched link must not forward without ordinary guards")
	}
}
