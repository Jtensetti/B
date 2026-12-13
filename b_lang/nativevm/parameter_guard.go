package main

import (
	"math"
	"math/big"
	"strings"
)

// A function can borrow an already canonical Bee value. Record updates,
// concatenation and sorting all copy before writing. Packed mutable storage
// never reaches this boundary: ordinary name reads materialize a snapshot.
// Do not use this path for guards whose callers require an independent copy.
func (m *machine) guardParameter(v any, typ string) any {
	switch v.(type) {
	case string:
		if typ == "Text" {
			return v
		}
	case *big.Int:
		if typ == "Int" {
			return v
		}
	case bool:
		if typ == "Bool" {
			return v
		}
	case []any, *object:
		if m.canonicalParameter(v, typ, 16) {
			return v
		}
	}
	return m.guard(v, typ)
}

// Check the actual values in order, never just a BIR annotation. Any possible
// conversion, projection or failure goes through guard with the original input
// so it preserves diagnostic order, edition rules and optional field defaults.
func (m *machine) canonicalParameter(v any, typ string, depth int) bool {
	if depth == 0 {
		return false
	}
	switch typ {
	case "Text":
		_, ok := v.(string)
		return ok
	case "Int":
		_, ok := v.(*big.Int)
		return ok
	case "Bool":
		_, ok := v.(bool)
		return ok
	case "Float":
		n, ok := v.(float64)
		return ok && !math.IsNaN(n) && !math.IsInf(n, 0)
	case "List[Int]":
		list, ok := v.([]any)
		for _, x := range list {
			if _, valid := x.(*big.Int); !valid {
				return false
			}
		}
		return ok
	case "List[Text]":
		list, ok := v.([]any)
		for _, x := range list {
			if _, valid := x.(string); !valid {
				return false
			}
		}
		return ok
	}

	// Keep the simple cases allocation-free. For nested types, delegate
	// argument boundaries to the same descriptor reader as guard.
	if strings.HasSuffix(typ, "]") {
		name, args, found := strings.Cut(typ[:len(typ)-1], "[")
		if !found {
			return false
		}
		if strings.ContainsAny(args, "[]") {
			if name != "List" {
				return false
			}
			_, parts := descriptor(typ)
			if len(parts) != 1 {
				return false
			}
			args = parts[0]
		}
		switch name {
		case "List":
			list, ok := v.([]any)
			if !ok || strings.ContainsRune(args, ',') {
				return false
			}
			elem := strings.TrimSpace(args)
			for _, x := range list {
				if !m.canonicalParameter(x, elem, depth-1) {
					return false
				}
			}
			return true
		case "Dict":
			o, ok := v.(*object)
			key, item, found := strings.Cut(args, ",")
			if !ok || !found || strings.TrimSpace(key) != "Text" || strings.ContainsRune(item, ',') {
				return false
			}
			elem := strings.TrimSpace(item)
			for i := range o.keys {
				if !m.canonicalParameter(o.value(i), elem, depth-1) {
					return false
				}
			}
			return true
		}
		return false
	}

	o, ok := v.(*object)
	if !ok {
		return false
	}
	fields := m.typedRecordFields(typ)
	if len(fields) == 0 || len(o.keys) != len(fields) {
		return false
	}
	for i, f := range fields {
		if o.keys[i] != f.Name || !m.canonicalParameter(o.value(i), f.Type, depth-1) {
			return false
		}
	}
	return true
}
