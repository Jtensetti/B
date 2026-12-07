package main

import (
	"encoding/json"
	"math/big"
	"strconv"
)

// A narrow, pure predicate can examine the row directly instead of doing
// separate interpreter and scope lookups for each comparison. The second
// result is false when the original evaluator must handle the row instead.
type rowPredicate func(row any) (bool, bool)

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
	if field == nil || literal == nil || (field.Op != "record_field" && field.Op != "field") ||
		len(field.Operands) != 1 || field.Operands[0] == nil || field.Operands[0].Op != "name" ||
		field.Operands[0].Value != binder || literal.Op != "literal" {
		return nil
	}
	key, ok := field.Value.(string)
	if !ok {
		return nil
	}
	var check func(any) (bool, bool)
	op, _ := e.Value.(string)
	switch constant := literal.Value.(type) {
	case string:
		if field.Type != "Text" || (op != "==" && op != "!=") {
			return nil
		}
		wantEqual := op == "=="
		check = func(value any) (bool, bool) {
			text, ok := value.(string)
			return (text == constant) == wantEqual, ok
		}
	case json.Number:
		if field.Type != "Int" {
			return nil
		}
		n, err := strconv.ParseInt(string(constant), 10, 64)
		if err != nil {
			return nil
		}
		test := relation(op)
		if test == nil {
			return nil
		}
		limit := big.NewInt(n)
		check = func(value any) (bool, bool) {
			v, ok := value.(*big.Int)
			if !ok || v == nil {
				return false, false
			}
			return test(v.Cmp(limit)), true
		}
	default:
		return nil
	}
	return func(row any) (bool, bool) {
		record, ok := row.(*object)
		if !ok || record == nil {
			return false, false
		}
		value, ok := record.lookup(key)
		if !ok {
			return false, false
		}
		return check(value)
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
