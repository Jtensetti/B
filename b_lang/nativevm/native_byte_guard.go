package main

import (
	"math/big"
	"strings"
)

// Only the exact built-in read-only byte ABI gets this path. No user
// expression, contract, record schema, number widening or mutable result
// can use a parameter copy eliminated here.
func nativeByteSignature(f *stmt) bool {
	return f != nil && f.Op == "fn" && f.Requires == nil && f.Ensures == nil && f.Type == "Int" &&
		len(f.Parameters) == 2 && f.Parameters[0].Type == "Int" && f.Parameters[1].Type == "List[Int]"
}

func isNativeByteLeaf(f *stmt) bool {
	if !nativeByteSignature(f) || f.Expression == nil || f.Expression.Op != "native_cabi_v1" ||
		f.Expression.Type != "Int" || len(f.Expression.Operands) != 2 {
		return false
	}
	for i, arg := range f.Expression.Operands {
		if arg == nil || arg.Op != "name" || arg.Value != f.Parameters[i].Name ||
			arg.Type != f.Parameters[i].Type || len(arg.Operands) != 0 {
			return false
		}
	}
	shape, ok := f.Expression.Value.(string)
	if !ok {
		return false
	}
	_, shape, _ = strings.Cut(shape, ":")
	_, shape, _ = strings.Cut(shape, ":")
	kind, _, _ := strings.Cut(shape, ":")
	return kind == "u64_bytes"
}

func (m *machine) checkReadOnlyIntList(value any) {
	list, ok := value.([]any)
	if !ok {
		m.guard(value, "List[Int]") // preserve the existing diagnostic
		return
	}
	for _, element := range list {
		if _, integer := element.(*big.Int); !integer {
			m.guard(element, "Int") // same diagnostic and validation order
		}
	}
}

// A raw input buffer owned by this invocation, never exposed as a Bee value.
type inlineNativeOctets []byte

// Recognize the same direct or one-hop, contract-free C ABI as call's
// read-only list path. Match the builtin AST, never a user function name.
func (m *machine) inlineNativeByteLeaf(f *stmt, operands []*expr) (*machine, *stmt) {
	if m.work != nil || len(operands) != 3 || !m.guardParameters || !nativeByteSignature(f) {
		return nil, nil
	}
	input := operands[2]
	if input == nil || input.Op != "core" || input.Type != "List[Int]" ||
		input.Value != "stdin_bytes" || len(input.Operands) != 0 {
		return nil, nil
	}
	if target, linked := m.links[f.Name]; linked {
		if _, forwarded := target.owner.links[target.function.Name]; !forwarded &&
			target.owner.work == nil && target.owner.guardParameters && isNativeByteLeaf(target.function) {
			return target.owner, target.function
		}
		return nil, nil
	}
	if isNativeByteLeaf(f) {
		return m, f
	}
	return nil, nil
}
