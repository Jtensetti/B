package main

import (
	"encoding/json"
	"math/big"
	"testing"
)

func TestRowPredicateMatchesInterpreter(t *testing.T) {
	field := func(key, typ string) *expr {
		return &expr{Op: "record_field", Type: typ, Value: key, Operands: []*expr{{Op: "name", Value: "row"}}}
	}
	cmp := func(op string, value *expr, literal any) *expr {
		return &expr{Op: "cmp", Value: op, Operands: []*expr{value, {Op: "literal", Value: literal}}}
	}
	text := cmp("==", field("state", "Text"), "open")
	numeric := cmp(">", field("amount", "Int"), json.Number("9007199254740992"))
	m := &machine{}
	env := &scope{values: map[string]any{}}
	for _, predicate := range []*expr{text, numeric, {Op: "and", Operands: []*expr{text, numeric}}, {Op: "or", Operands: []*expr{text, numeric}}} {
		plan := planRowPredicate(predicate, "row")
		if plan == nil {
			t.Fatal("expected supported predicate")
		}
		for _, state := range []string{"open", "closed"} {
			for _, digits := range []string{"-99999999999999999999", "9007199254740992", "9007199254740993", "99999999999999999999"} {
				for _, obj := range []*object{newObject(), newTypedObject([]string{"state", "amount"})} {
					number, _ := new(big.Int).SetString(digits, 10)
					if obj.small == nil {
						obj.set("amount", number)
						obj.set("state", state)
					} else {
						obj.setTyped(0, state)
						obj.setTyped(1, number)
					}
					env.values["row"] = obj
					got, ok := plan(obj)
					if !ok || got != m.eval(predicate, env).(bool) {
						t.Fatalf("%s %s %s: plan got %t/%t", predicate.Op, state, digits, got, ok)
					}
				}
			}
		}
	}
	missing := newObject()
	missing.set("state", "open")
	for op, want := range map[string]bool{"and": false, "or": true} {
		plan := planRowPredicate(&expr{Op: op, Operands: []*expr{text, numeric}}, "row")
		v, ok := plan(missing)
		if ok != want || (ok && !v) {
			t.Fatalf("%s: got %t/%t", op, v, ok)
		}
	}
	if _, ok := planRowPredicate(numeric, "row")(missing); ok || planRowPredicate(numeric, "other") != nil ||
		planRowPredicate(&expr{Op: "call"}, "row") != nil {
		t.Fatal("incorrectly specialized unresolved field, other binder or call")
	}
}
