package main

import (
	"math"
	"math/big"
	"slices"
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
	case *object, []any, *storedList:
		if m.canonicalParameter(v, typ, 16) {
			return v
		}
		if list, ok := listItems(v); ok {
			// A list may mix constructors with different field orders. Validate
			// and project one row at a time, preserving the first error.
			name, args := descriptor(typ)
			if name == "List" && len(args) == 1 && len(m.typedRecordFields(args[0])) > 1 {
				out := make([]any, len(list))
				for i, raw := range list {
					out[i] = m.guardParameter(raw, args[0])
				}
				return out
			}
		} else if ordered := m.orderParameter(v.(*object), m.typedRecordFields(typ)); ordered != nil {
			return ordered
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
		list, ok := listItems(v)
		if !ok {
			return false
		}
		for _, x := range list {
			if _, valid := x.(*big.Int); !valid {
				return false
			}
		}
		return ok
	case "List[Text]":
		list, ok := listItems(v)
		if !ok {
			return false
		}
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
		switch name {
		case "List":
			if strings.ContainsAny(args, "[]") {
				_, parts := descriptor(typ)
				if len(parts) != 1 {
					return false
				}
				args = parts[0]
			} else if strings.ContainsRune(args, ',') {
				return false
			}
			list, ok := listItems(v)
			if !ok {
				return false
			}
			elem := strings.TrimSpace(args)
			if depth > 2 && len(list) > 1 && !strings.HasSuffix(elem, "]") {
				if fields := m.typedRecordFields(elem); len(fields) > 0 && len(fields) <= maxDenseFields {
					return m.canonicalRecordList(list, fields, depth-2)
				}
			}
			for _, x := range list {
				if !m.canonicalParameter(x, elem, depth-1) {
					return false
				}
			}
			return true
		case "Dict":
			o, ok := v.(*object)
			key, item, found := strings.Cut(args, ",")
			if !ok || !found || strings.TrimSpace(key) != "Text" {
				return false
			}
			if strings.ContainsRune(item, ',') {
				_, parts := descriptor(typ)
				if len(parts) != 2 {
					return false
				}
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

// A dense record list often shares one immutable key slice. Check its
// order once per layout, but always check every cell of every row.
func (m *machine) canonicalRecordList(list []any, fields []field, depth int) bool {
	var layout *string
	for _, v := range list {
		row, ok := v.(*object)
		if !ok || len(row.keys) != len(fields) {
			return false
		}
		if layout != &row.keys[0] {
			for i := range fields {
				if row.keys[i] != fields[i].Name {
					return false
				}
			}
			layout = &row.keys[0]
		}
		cells := row.slots()
		if cells == nil {
			for i := range fields {
				if !m.canonicalParameter(row.value(i), fields[i].Type, depth) {
					return false
				}
			}
			continue
		}
		for i, cell := range cells {
			switch fields[i].Type {
			case "Text":
				_, ok = cell.(string)
			case "Int":
				_, ok = cell.(*big.Int)
			case "Bool":
				_, ok = cell.(bool)
			default:
				ok = m.canonicalParameter(cell, fields[i].Type, depth)
			}
			if !ok {
				return false
			}
		}
	}
	return true
}

// Cache only the permutation of the last pair of immutable layouts. Each
// parameter must still check its own cells, including nested values.
type parameterOrder struct {
	source  *string
	target  *field
	keys    []string
	indices [maxDenseFields]uint8
}

func (m *machine) orderParameter(row *object, fields []field) *object {
	if len(fields) < 2 || len(fields) > maxDenseFields || len(row.keys) != len(fields) {
		return nil
	}
	cells := row.slots()
	if cells == nil {
		return nil
	}
	var plan *parameterOrder
	for _, cached := range m.parameterOrders {
		if cached != nil && cached.source == &row.keys[0] && cached.target == &fields[0] &&
			len(cached.keys) == len(fields) {
			plan = cached
			break
		}
	}
	if plan == nil {
		plan = &parameterOrder{source: &row.keys[0], target: &fields[0], keys: make([]string, len(fields))}
		var used [maxDenseFields]bool
		for i, f := range fields {
			j := slices.Index(row.keys, f.Name)
			if j < 0 || used[j] {
				return nil
			}
			used[j] = true
			plan.keys[i], plan.indices[i] = f.Name, uint8(j)
		}
		m.parameterOrders[m.parameterOrderNext%uint8(len(m.parameterOrders))] = plan
		m.parameterOrderNext++
	}
	out := newTypedObject(plan.keys)
	ordered := out.slots()
	for i, f := range fields {
		cell := cells[plan.indices[i]]
		if !m.canonicalParameter(cell, f.Type, 14) {
			return nil
		}
		ordered[i] = cell
	}
	return out
}
