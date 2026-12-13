package main

import (
	"encoding/json"
	"math/big"
)

// A narrow, pure predicate can examine the row directly instead of doing
// separate interpreter and scope lookups for each comparison. The second
// result is false when the original evaluator must handle the row instead.
type rowPredicate func(row any) (bool, bool)

// A projection only skips the interpreter for a single field of the
// current binder. Missing fields (including optional ones) and different
// row shapes stay with eval, which owns the edition's error behavior.
type rowField struct {
	schema *string
	slot   int
	key    string
	valid  bool
}

func planRowField(field *expr, binder string) rowField {
	if field == nil || (field.Op != "record_field" && field.Op != "field") ||
		len(field.Operands) != 1 || field.Operands[0] == nil || field.Operands[0].Op != "name" ||
		len(field.Operands[0].Operands) != 0 || field.Operands[0].Value != binder {
		return rowField{}
	}
	key, ok := field.Value.(string)
	return rowField{key: key, valid: ok}
}

func (f *rowField) read(row any) (any, bool) {
	record, ok := row.(*object)
	if !ok || record == nil {
		return nil, false
	}
	if record.slots() == nil {
		return record.lookup(f.key)
	}
	// Typed rows share immutable schema keys, never values. Cache a
	// slot per running reducer, not on the shared expression tree.
	if len(record.keys) > f.slot && &record.keys[0] == f.schema {
		return record.slots()[f.slot], true
	}
	for i, key := range record.keys {
		if key == f.key {
			f.schema, f.slot = &record.keys[0], i
			return record.slots()[i], true
		}
	}
	return nil, false
}

func planRowPredicate(e *expr, binder string) rowPredicate {
	if direct := buildRowPredicate(e, binder, 4); direct != nil {
		return direct
	}
	// A split can already have been bound to a name. Reuse the pure
	// text guard without re-reading, re-splitting or moving the source.
	budget := 32
	guard, ok := planCompoundTextGuard(e, binder, &budget)
	if !ok || e == nil {
		return nil
	}
	return func(row any) (bool, bool) {
		text, ok := row.(string)
		if !ok {
			return false, false
		}
		return guard.matches(text), true
	}
}

func buildRowPredicate(e *expr, binder string, remaining int) rowPredicate {
	if e == nil || remaining == 0 {
		return nil
	}
	if (e.Op == "and" || e.Op == "or") && len(e.Operands) == 2 {
		left := buildRowPredicate(e.Operands[0], binder, remaining-1)
		right := buildRowPredicate(e.Operands[1], binder, remaining-1)
		if left == nil || right == nil {
			return nil
		}
		isAnd := e.Op == "and"
		return func(row any) (bool, bool) {
			v, ok := left(row)
			if !ok || v != isAnd {
				return v, ok
			}
			return right(row)
		}
	}
	if e.Op != "cmp" || len(e.Operands) != 2 {
		return nil
	}
	field, literal := e.Operands[0], e.Operands[1]
	op, _ := e.Value.(string)
	if isIntBinder(field, binder) {
		return intLiteralPredicate(literal, op, false)
	}
	if isIntBinder(literal, binder) {
		return intLiteralPredicate(field, op, true)
	}
	projection := planRowField(field, binder)
	if literal == nil || !projection.valid {
		return nil
	}
	var check rowPredicate
	switch field.Type {
	case "Text":
		constant, ok := literal.Value.(string)
		if !ok || literal.Op != "literal" || (op != "==" && op != "!=") {
			return nil
		}
		wantEqual := op == "=="
		check = func(value any) (bool, bool) {
			text, ok := value.(string)
			return (text == constant) == wantEqual, ok
		}
	case "Int":
		check = intLiteralPredicate(literal, op, false)
		if check == nil {
			return nil
		}
	default:
		return nil
	}
	return func(row any) (bool, bool) {
		value, ok := projection.read(row)
		if !ok {
			return false, false
		}
		return check(value)
	}
}

func isIntBinder(e *expr, binder string) bool {
	return e != nil && e.Op == "name" && e.Value == binder && e.Type == "Int" && len(e.Operands) == 0
}

// Plan only a numeric literal or its syntactic negation. A guard, call or
// computed bound must keep its evaluation order, including on an empty input.
func intLiteralPredicate(e *expr, op string, reversed bool) rowPredicate {
	negated := e != nil && e.Op == "neg" && len(e.Operands) == 1
	if negated {
		e = e.Operands[0]
	}
	if e == nil || e.Op != "literal" || len(e.Operands) != 0 {
		return nil
	}
	raw, ok := e.Value.(json.Number)
	test := relation(op)
	// Bound speculative decimal parsing. Longer constants stay on the
	// interpreter's exact path and are only parsed when actually needed.
	if !ok || len(raw) > 256 || test == nil {
		return nil
	}
	limit, ok := new(big.Int).SetString(string(raw), 10)
	if !ok {
		return nil
	}
	if negated {
		limit.Neg(limit)
	}
	return func(value any) (bool, bool) {
		v, ok := value.(*big.Int)
		if !ok || v == nil {
			return false, false
		}
		order := v.Cmp(limit)
		if reversed {
			order = -order
		}
		return test(order), true
	}
}

func relation(op string) func(int) bool {
	switch op {
	case "==":
		return func(n int) bool { return n == 0 }
	case "!=":
		return func(n int) bool { return n != 0 }
	case "<":
		return func(n int) bool { return n < 0 }
	case "<=":
		return func(n int) bool { return n <= 0 }
	case ">":
		return func(n int) bool { return n > 0 }
	case ">=":
		return func(n int) bool { return n >= 0 }
	default:
		return nil
	}
}
