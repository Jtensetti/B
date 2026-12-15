package main

import (
	"bufio"
	"strings"
	"testing"
)

func TestStaticTextListOwnership(t *testing.T) {
	var m, other machine
	literal := func(v string) *expr { return &expr{Op: "literal", Value: v} }
	list := &expr{Op: "list", Operands: []*expr{literal("ö"), literal("a"), literal("ö")}}
	first := m.eval(list, nil).([]any)
	if got := sortedValues(first); got[0] != "a" || first[0] != "ö" {
		t.Fatal("sorting mutated a literal")
	}
	extended := m.binary("add", first, []any{"b"}).([]any)
	extended[0] = "different"
	again := m.eval(list, nil).([]any)
	if &again[0] != &first[0] || again[0] != "ö" || again[1] != "a" || again[2] != "ö" || cap(again) != len(again) {
		t.Fatal("literal changed or was not reused")
	}
	if &other.eval(list, nil).([]any)[0] == &first[0] {
		t.Fatal("literal shared across machines")
	}
	budget := len(first)
	m.work = &budget
	if _, err := jsonObservation(func() any { return m.eval(list, nil) }); !strings.HasPrefix(err, "E_LIMIT:") {
		t.Fatal("cached list skipped work accounting", err)
	}
}

func TestStaticTextListBoundsAndEffects(t *testing.T) {
	m := machine{in: bufio.NewReader(strings.NewReader("one\ntwo\n"))}
	fixed := &expr{Op: "literal", Value: "prefix"}
	input := &expr{Op: "core", Value: "read_line"}
	mixed := &expr{Op: "list", Type: "List[Text]", Operands: []*expr{fixed, input}}
	for _, want := range []string{"one", "two"} {
		if got := m.eval(mixed, nil).([]any)[1]; got != want {
			t.Fatal(got)
		}
	}
	m.eval(&expr{Op: "list", Type: "List[Text]", Operands: []*expr{fixed, {Op: "literal", Value: true}}}, nil)
	large := &expr{Op: "list"}
	for i := 0; i < 33; i++ {
		large.Operands = append(large.Operands, fixed)
	}
	m.eval(large, nil)
	if m.textLists != nil {
		t.Fatal("retained a dynamic, mistyped or oversized list")
	}
	for i := 0; i < 100; i++ {
		m.eval(&expr{Op: "list", Operands: []*expr{fixed}}, nil)
	}
	if len(m.textLists) != 64 {
		t.Fatalf("cached %d text lists", len(m.textLists))
	}
}

func BenchmarkTextLiteralList(b *testing.B) {
	var m machine
	list := &expr{Op: "list", Type: "List[Text]"}
	for _, text := range []string{"a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o", "p"} {
		list.Operands = append(list.Operands, &expr{Op: "literal", Value: text})
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		if m.eval(list, nil).([]any)[5] != "f" {
			b.Fatal("wrong list")
		}
	}
}
