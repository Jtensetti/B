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
					if obj.slots() == nil {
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

func TestNamedTextListCompoundPredicateMatchesMetered(t *testing.T) {
	e := textSegmentSummary("unused", "|")
	positive, ending := e.Operands[1], e.Operands[2]
	e.Operands[0] = &expr{Op: "name", Value: "rows"}
	e.Operands[1] = &expr{Op: "and", Operands: []*expr{positive, ending}}
	e.Operands[2] = &expr{Op: "or", Operands: []*expr{
		{Op: "not", Operands: []*expr{positive}},
		{Op: "contains", Operands: []*expr{{Op: "literal", Value: "蜂"}, {Op: "name", Value: "line"}}},
	}}
	for _, rows := range [][]any{nil, {"Åサービス", "Å蜂", "Å", "サービス", "", "🐝"}} {
		s := (&scope{}).child()
		s.values["rows"] = rows
		got := (&machine{}).summarize(e, s)
		work := 500
		want := (&machine{work: &work}).summarize(e, s)
		if !equal(got, want) {
			t.Fatalf("rows %q: planned %v, metered %v", rows, got, want)
		}
	}
	guard := planRowPredicate(e.Operands[1], "line")
	if guard == nil {
		t.Fatal("named text rows did not activate a predicate plan")
	}
	if _, ok := guard([]any{"Åサービス"}); ok {
		t.Fatal("non-text rows must retain ordinary evaluation")
	}
	e.Operands[1].Operands[1] = &expr{Op: "core", Value: "read_line"}
	if planRowPredicate(e.Operands[1], "line") != nil {
		t.Fatal("effectful predicates must retain ordinary evaluation")
	}
}
