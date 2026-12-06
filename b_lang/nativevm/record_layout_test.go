package main

import (
	"slices"
	"strings"
	"testing"
)

func TestSmallNamedRecordPlanPreservesLayoutAndRowOwnership(t *testing.T) {
	program := `{"schema":"bir","version":2,"rules":1,"statements":[
	  {"op":"fn","name":"row","parameters":[{"name":"amount","type":"Int"}],"expression":{
	    "op":"record_make","value":{"record":"Invoice","fields":["value","label"]},
	    "operands":[{"op":"name","value":"amount"},{"op":"literal","value":"ä\\\""}]}}
	]}`
	code := loadProgram([]byte(program))
	e := code.Statements[0].Expression
	if e.record == nil || !slices.Equal(e.record.keys, []string{"value", "label"}) ||
		cap(e.record.keys) != len(e.record.keys) {
		t.Fatalf("unexpected layout: %v", e.record)
	}
	scope := (&scope{}).child()
	m := &machine{}
	scope.values["amount"] = integer(4)
	first := m.eval(e, scope).(*object)
	scope.values["amount"] = integer(7)
	second := m.eval(e, scope).(*object)
	if first.small == nil || second.small == nil {
		t.Fatal("expected independent inline records")
	}
	if render(first, "json") != `{"value": 4, "label": "ä\\\""}` ||
		render(second, "json") != `{"value": 7, "label": "ä\\\""}` {
		t.Fatalf("wrong retained rows: %s %s", render(first, "json"), render(second, "json"))
	}
	first.set("extra", "one")
	if _, ok := second.lookup("extra"); ok || !slices.Equal(second.keys, []string{"value", "label"}) {
		t.Fatal("extending a record changed a different row")
	}
	duplicate := strings.Replace(program, `"value","label"`, `"value","value"`, 1)
	e = loadProgram([]byte(duplicate)).Statements[0].Expression
	if e.record != nil || len(m.eval(e, scope).(*object).keys) != 1 {
		t.Fatal("duplicate field changed historical fallback")
	}
}
