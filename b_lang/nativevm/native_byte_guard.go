package main

import (
	"math/big"
	"strings"
)

const maxNativeInput = 128 << 20

// Only the exact built-in read-only byte ABI gets this path. No user
// expression, contract, record schema, number widening or mutable result
// can use a parameter copy eliminated here.
func nativeByteSignature(f *stmt) bool {
	if f == nil || f.Op != "fn" || f.Requires != nil || f.Ensures != nil || f.Type != "Int" {
		return false
	}
	n := len(f.Parameters)
	return (n == 1 || n == 2 && f.Parameters[0].Type == "Int") && f.Parameters[n-1].Type == "List[Int]"
}

func isNativeByteLeaf(f *stmt) bool {
	if !nativeByteSignature(f) || f.Expression == nil || f.Expression.Op != "native_cabi_v1" ||
		f.Expression.Type != "Int" || len(f.Expression.Operands) != len(f.Parameters) {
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
	return ((kind == "u64_bytes" || kind == "u64_seed_last_bytes") && len(f.Parameters) == 2) ||
		(kind == "size_bytes" && len(f.Parameters) == 1)
}

func (m *machine) checkReadOnlyIntList(value any) {
	list, ok := listItems(value)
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
	if len(operands) < 2 {
		return nil, nil
	}
	input := operands[len(operands)-1]
	if input == nil || (input.Op != "core" && !(m.preview && input.Op == "builtin")) || input.Type != "List[Int]" ||
		input.Value != "stdin_bytes" || len(input.Operands) != 0 {
		return nil, nil
	}
	return m.readOnlyByteLeaf(f, len(operands))
}

func (m *machine) readOnlyByteLeaf(f *stmt, operands int) (*machine, *stmt) {
	if m.work != nil || !m.guardParameters || !nativeByteSignature(f) || operands != len(f.Parameters)+1 {
		return nil, nil
	}
	owner, leaf := m, f
	if target, linked := m.links[f.Name]; linked {
		owner, leaf = target.owner, target.function
		if _, forwarded := owner.links[leaf.Name]; forwarded || owner.work != nil || !owner.guardParameters {
			return nil, nil
		}
	}
	if !isNativeByteLeaf(leaf) || len(f.Parameters) != len(leaf.Parameters) ||
		(m.preview && len(leaf.Parameters) == 2 && leaf.Parameters[0].Name == leaf.Parameters[1].Name) {
		return nil, nil
	}
	return owner, leaf
}
