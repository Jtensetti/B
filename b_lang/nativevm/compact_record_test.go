package main

import (
	"encoding/json"
	"testing"
)

func recLit(v any) *expr { return &expr{Op: "literal", Value: v} }

func TestCompactRecordChangesDoNotAffectOtherValuesOrOrder(t *testing.T) {
	m := &machine{}
	s := (&scope{}).child()
	e := &expr{Op: "record", Value: []any{"z", "a"}, Operands: []*expr{recLit(nil), recLit(json.Number("7"))}}
	a, b := m.eval(e, s).(*object), m.eval(e, s).(*object)
	if a.data != nil || b.data != nil || &a.keys[0] != &b.keys[0] {
		t.Fatal("layout was not shared")
	}
	if v, ok := a.get("z"); v != nil || !ok {
		t.Fatal("null field was not present")
	}
	if _, ok := a.get("absent"); ok {
		t.Fatal("missing field was found")
	}
	update := &expr{Op: "record_with", Value: []any{"a", "extra"},
		Operands: []*expr{recLit(a), recLit(json.Number("8")), recLit(true)}}
	c := m.eval(update, s).(*object)
	if got := render(c, "compact"); got != `{"z":null,"a":8,"extra":true}` {
		t.Fatal(got)
	}
	for _, old := range []*object{a, b} {
		if got := render(old, "compact"); got != `{"z":null,"a":7}` {
			t.Fatalf("shared shape/value changed: %s", got)
		}
	}
	if !equal(a, parseJSON(`{"a":7,"z":null}`)) {
		t.Fatal("shape storage affected object equality")
	}
}
func TestLegacyDuplicateKeyStillUsesOriginalOrder(t *testing.T) {
	m := &machine{}
	e := &expr{Op: "record", Value: []any{"a", "b", "a"}, Operands: []*expr{recLit("first"), recLit(nil), recLit("last")}}
	obj := m.eval(e, (&scope{}).child()).(*object)
	if obj.data == nil || render(obj, "compact") != `{"a":"last","b":null}` {
		t.Fatal("duplicate key did not use legacy behavior")
	}
}

func FuzzCompactRecordMatchesMaps(f *testing.F) {
	f.Add([]byte{0, 1, 2, 3}, "new", "replacement")
	f.Add([]byte{8, 9, 10}, "c", "\x00")
	f.Fuzz(func(t *testing.T, data []byte, key, value string) {
		if len(data) > 8 {
			data = data[:8]
		}
		if len(key) > 128 || len(value) > 256 {
			return
		}
		keys := make([]string, len(data))
		slots := make([]any, len(data))
		plain := newObject()
		for i, b := range data {
			keys[i] = string(rune('a' + i))
			switch b % 3 {
			case 0:
				slots[i] = nil
			case 1:
				slots[i] = integer(int(b))
			case 2:
				slots[i] = string(rune(b))
			}
			plain.set(keys[i], slots[i])
		}
		compact := &object{keys: keys, slots: slots}
		old := render(compact, "compact")
		if old != render(plain, "compact") || !equal(compact, plain) {
			t.Fatal("fixed-layout record differs from map")
		}
		one, two := compact.copy(), plain.copy()
		one.set(key, value)
		two.set(key, value)
		if render(one, "compact") != render(two, "compact") || !equal(one, two) ||
			render(compact, "compact") != old || render(plain, "compact") != old {
			t.Fatal("record copy changed values, order, or the original")
		}
	})
}
