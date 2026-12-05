package main

import "math/big"

// A count of rows with an equal earlier ID is a membership test, not a
// pairwise search. Only accept projections that can be inspected with no
// side effects; if an older or dynamically guarded program has different
// values, let the original evaluator retain its diagnostics and ordering.
func historyIdentityCount(xs []any, predicate *expr, past, current string) (int, bool) {
	if past == current || predicate.Op != "cmp" || predicate.Value != "==" || len(predicate.Operands) != 2 {
		return 0, false
	}
	left, right := predicate.Operands[0], predicate.Operands[1]
	if left.Type != right.Type || (left.Type != "Int" && left.Type != "Text") {
		return 0, false
	}
	field, ok := historyIdentityProjection(left, right, past, current)
	if !ok {
		return 0, false
	}
	if len(xs) < 2 {
		return 0, true
	}
	seen := map[any]struct{}{}
	n := 0
	for _, row := range xs {
		v := row
		if field != "" {
			record, ok := row.(*object)
			if !ok || record == nil {
				return 0, false
			}
			v, ok = record.lookup(field)
			if !ok {
				return 0, false
			}
		}
		var key any
		if left.Type == "Int" {
			value, ok := v.(*big.Int)
			if !ok || value == nil {
				return 0, false
			}
			if value.IsInt64() {
				key = value.Int64()
			} else {
				key = value.String()
			}
		} else {
			value, ok := v.(string)
			if !ok {
				return 0, false
			}
			key = value
		}
		if _, exists := seen[key]; exists {
			n++
		} else {
			seen[key] = struct{}{}
		}
	}
	return n, true
}

func historyIdentityProjection(left, right *expr, past, current string) (string, bool) {
	op := left.Op
	if op != right.Op {
		return "", false
	}
	field := ""
	switch op {
	case "name":
	case "field", "record_field":
		var ok bool
		field, ok = left.Value.(string)
		if !ok || field == "" || right.Value != field || len(left.Operands) != 1 || len(right.Operands) != 1 {
			return "", false
		}
		left, right = left.Operands[0], right.Operands[0]
	default:
		return "", false
	}
	if left.Op != "name" || right.Op != "name" {
		return "", false
	}
	return field, left.Value == past && right.Value == current || left.Value == current && right.Value == past
}
