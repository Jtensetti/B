package main

import "testing"

func TestCoreTextPredicateUsesNoTemporaryHeapArguments(t *testing.T) {
	m := machine{}
	local := &scope{}
	literal := func(s string) *expr { return &expr{Op: "literal", Value: s, Type: "Text"} }
	predicate := &expr{Op: "core", Value: "str_contains", Type: "Bool",
		Operands: []*expr{literal("Bee and Hive"), literal("Hive")}}
	n := testing.AllocsPerRun(100, func() {
		if m.eval(predicate, local) != true {
			t.Fatal("expected text predicate to be true")
		}
	})
	if n != 0 {
		t.Fatalf("core text predicate used %.0f heap allocations", n)
	}
}
