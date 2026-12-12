package main

import "strings"

// Resolve only contract-free, positional integer-result leaves. The Bee
// guards on immutable Int and Text arguments are identities on success.
// Keep native range checks and every provider call inside invoke.
func (m *machine) integerLeaf(f *stmt, argc int) (*machine, *expr) {
	if !m.preview || m.work != nil || !m.guardParameters || f == nil ||
		f.Op != "fn" || f.Type != "Int" || f.Requires != nil || f.Ensures != nil ||
		len(f.Parameters) != argc || argc > 2 {
		return nil, nil
	}
	owner, leaf := m, f
	if target, linked := m.links[f.Name]; linked {
		owner, leaf = target.owner, target.function
		if owner == nil || owner.work != nil || !owner.guardParameters || leaf == nil ||
			leaf.Op != "fn" || leaf.Type != "Int" || leaf.Requires != nil ||
			leaf.Ensures != nil || len(leaf.Parameters) != argc {
			return nil, nil
		}
		if _, forwarded := owner.links[leaf.Name]; forwarded {
			return nil, nil
		}
	}
	body := leaf.Expression
	if body == nil || body.Op != "native_cabi_v1" || body.Type != "Int" || len(body.Operands) != argc {
		return nil, nil
	}
	descriptor, _ := body.Value.(string)
	_, tail, _ := strings.Cut(descriptor, ":")
	_, tail, _ = strings.Cut(tail, ":")
	kind, _, _ := strings.Cut(tail, ":")
	switch kind {
	case "i32":
		if argc == 0 {
			return nil, nil
		}
	case "i64":
	case "u64":
		if argc != 0 {
			return nil, nil
		}
	case "u64_text":
		if argc != 2 {
			return nil, nil
		}
	default:
		return nil, nil
	}
	for i, arg := range body.Operands {
		want := "Int"
		if kind == "u64_text" && i == 1 {
			want = "Text"
		}
		p := leaf.Parameters[i]
		if p.Type != want || f.Parameters[i].Type != want || arg == nil ||
			arg.Op != "name" || arg.Value != p.Name || arg.Type != want || len(arg.Operands) != 0 ||
			(i > 0 && p.Name == leaf.Parameters[0].Name) {
			return nil, nil
		}
	}
	return owner, body
}
