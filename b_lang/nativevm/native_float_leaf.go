package main

import "strings"

func nativeFloatSignature(f *stmt) bool {
	if f == nil || f.Op != "fn" || f.Requires != nil || f.Ensures != nil ||
		f.Type != "Float" || len(f.Parameters) == 0 || len(f.Parameters) > 2 {
		return false
	}
	for _, p := range f.Parameters {
		if p.Type != "Float" {
			return false
		}
	}
	return true
}

func isNativeFloatLeaf(f *stmt) bool {
	if !nativeFloatSignature(f) || f.Expression == nil || f.Expression.Op != "native_cabi_v1" ||
		f.Expression.Type != "Float" || len(f.Expression.Operands) != len(f.Parameters) {
		return false
	}
	// Interpreter scopes bind by name, not position.
	if len(f.Parameters) == 2 && f.Parameters[0].Name == f.Parameters[1].Name {
		return false
	}
	for i, arg := range f.Expression.Operands {
		if arg == nil || arg.Op != "name" || arg.Value != f.Parameters[i].Name ||
			arg.Type != "Float" || len(arg.Operands) != 0 {
			return false
		}
	}
	descriptor, ok := f.Expression.Value.(string)
	if !ok {
		return false
	}
	_, tail, _ := strings.Cut(descriptor, ":")
	_, tail, _ = strings.Cut(tail, ":")
	kind, _, _ := strings.Cut(tail, ":")
	return kind == "f64"
}
