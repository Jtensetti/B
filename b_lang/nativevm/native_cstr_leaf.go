package main

import "strings"

func nativeCStringSignature(f *stmt) bool {
	return f != nil && f.Op == "fn" && f.Requires == nil && f.Ensures == nil &&
		f.Type == "Int" && len(f.Parameters) == 1 && f.Parameters[0].Type == "Text"
}

func isNativeCStringLeaf(f *stmt) bool {
	if !nativeCStringSignature(f) || f.Expression == nil || f.Expression.Op != "native_cabi_v1" ||
		f.Expression.Type != "Int" || len(f.Expression.Operands) != 1 {
		return false
	}
	arg := f.Expression.Operands[0]
	if arg == nil || arg.Op != "name" || arg.Value != f.Parameters[0].Name ||
		arg.Type != "Text" || len(arg.Operands) != 0 {
		return false
	}
	descriptor, ok := f.Expression.Value.(string)
	if !ok {
		return false
	}
	_, tail, _ := strings.Cut(descriptor, ":")
	_, tail, _ = strings.Cut(tail, ":")
	kind, _, _ := strings.Cut(tail, ":")
	return kind == "i32_cstr"
}
