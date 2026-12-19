package main

import (
	"encoding/json"
	"math/big"
	"testing"
)

func storedTestList(values ...any) *storedList {
	var blocks storedListBlocks
	return blocks.next(values)
}

func TestStoredListBlocksKeepIndependentClippedCells(t *testing.T) {
	var blocks storedListBlocks
	values := make([]*storedList, 17)
	for i := range values {
		cells := make([]any, 1, 4)
		cells[0] = integer(i)
		values[i] = blocks.next(cells)
		if cap(values[i].items) != len(values[i].items) {
			t.Fatal("stored list exposed spare capacity")
		}
	}
	if len(blocks.remaining) != storedListBlockSize-1 {
		t.Fatalf("unexpected descriptor tail %d", len(blocks.remaining))
	}
	values[0].items[0] = nil
	values[0].items = append(values[0].items, false)
	if values[1].items[0].(*big.Int).Int64() != 1 || len(values[1].items) != 1 {
		t.Fatal("stored lists shared writable cells")
	}
	if _, ok := listItems((*storedList)(nil)); ok {
		t.Fatal("accepted nil stored list")
	}
}

func TestStoredListValueOperationsMatchOrdinaryLists(t *testing.T) {
	left := storedTestList(integer(3), integer(1), integer(2))
	right := []any{integer(3), integer(1), integer(2)}
	if !equal(left, right) || !equal(right, left) || compare("<", left, []any{integer(4)}) != true ||
		render(left, "compact") != "[3,1,2]" || render(left, "print") != "[3, 1, 2]" {
		t.Fatal("stored list comparison or rendering differs")
	}
	var m machine
	joined := m.binary("add", left, storedTestList(integer(4))).([]any)
	joined[0] = nil
	if render(left, "compact") != "[3,1,2]" || render(joined, "compact") != "[null,1,2,4]" {
		t.Fatal("concatenation aliased stored input")
	}
	if render(m.word("sorted", []any{left}), "compact") != "[1,2,3]" ||
		render(m.word("sum", []any{left}), "compact") != "6" ||
		render(m.word("min_of", []any{left}), "compact") != "1" ||
		m.word("len", []any{left}).(*big.Int).Int64() != 3 {
		t.Fatal("stored list core operation differs")
	}
	text := storedTestList("A", "B")
	if m.word("join", []any{text, "-"}) != "A-B" {
		t.Fatal("stored text list join differs")
	}
}

func TestStoredListGuardsPreserveBorrowingAndConversions(t *testing.T) {
	ints := storedTestList(integer(1), integer(2))
	m := machine{rules: 1}
	if m.guardParameter(ints, "List[Int]") != ints || !m.canonicalParameter(ints, "List[Int]", 16) {
		t.Fatal("canonical stored list was copied or rejected")
	}
	for rules := 1; rules <= 3; rules++ {
		m.rules = rules
		want, wantErr := jsonObservation(func() any { return m.guard([]any{integer(1), integer(2)}, "List[Float]") })
		got, gotErr := jsonObservation(func() any { return m.guard(ints, "List[Float]") })
		if got != want || gotErr != wantErr || render(ints, "compact") != "[1,2]" {
			t.Fatalf("rules %d stored guard: %q / %q, want %q / %q", rules, got, gotErr, want, wantErr)
		}
	}
	nested := storedTestList(storedTestList("bee"), storedTestList("hive"))
	if !m.canonicalParameter(nested, "List[List[Text]]", 16) ||
		render(m.guardOwnedJSON(nested, "List[List[Text]]"), "compact") != `[["bee"],["hive"]]` {
		t.Fatal("nested stored list guard differs")
	}
	bad := storedTestList(integer(1), false)
	want, wantErr := jsonObservation(func() any { return m.guard([]any{integer(1), false}, "List[Int]") })
	got, gotErr := jsonObservation(func() any { return m.guard(bad, "List[Int]") })
	if got != want || gotErr != wantErr {
		t.Fatalf("stored guard: %q / %q, want %q / %q", got, gotErr, want, wantErr)
	}
}

func TestStoredListInterpreterConsumers(t *testing.T) {
	list := storedTestList(integer(3), integer(1), integer(2))
	literal := &expr{Op: "literal", Value: list}
	number := func(n string) *expr { return &expr{Op: "literal", Value: json.Number(n)} }
	var m machine
	if got := m.eval(&expr{Op: "index", Operands: []*expr{literal, number("-1")}}, &scope{}); !equal(got, integer(2)) {
		t.Fatal("stored list index differs")
	}
	if got := m.eval(&expr{Op: "contains", Operands: []*expr{number("1"), literal}}, &scope{}); got != true {
		t.Fatal("stored list membership differs")
	}
	each := &expr{Op: "list_comp", Value: "item", Operands: []*expr{
		literal, {Op: "name", Value: "item"},
	}}
	if render(m.eval(each, &scope{}), "compact") != "[3,1,2]" {
		t.Fatal("stored list iteration differs")
	}
	history := &expr{Op: "history_count", Value: map[string]any{
		"past": "past", "current": "current", "mode": "earlier", "plan": nil,
	}, Operands: []*expr{literal, {
		Op: "cmp", Value: "<", Operands: []*expr{{Op: "name", Value: "past"}, {Op: "name", Value: "current"}},
	}}}
	if got := m.history(history, &scope{}).(*big.Int).Int64(); got != 1 {
		t.Fatalf("stored history count %d", got)
	}
	summary := &expr{Op: "summarize", Value: map[string]any{
		"binder": "item", "fields": []any{[]any{"total", "sum", json.Number("1"), nil, nil}},
	}, Operands: []*expr{literal, {Op: "name", Type: "Int", Value: "item"}}}
	if got := m.summarize(summary, &scope{}).(*object).value(0); !equal(got, integer(6)) {
		t.Fatal("stored summary differs")
	}
}

func TestStoredListOptimizedConsumersUseSameCells(t *testing.T) {
	ints := storedTestList(integer(1), integer(2), integer(3))
	row, ok := numericRow(ints)
	if !ok || len(row) != 3 || row[2] != 3 {
		t.Fatal("stored numeric row rejected")
	}
	var m machine
	m.checkReadOnlyIntList(ints)
	s := (&scope{}).child()
	s.values["rows"] = ints
	projection := &expr{Op: "list_comp", Type: "List[Int]", Value: "item", Operands: []*expr{
		{Op: "name", Value: "rows"}, {Op: "literal", Type: "Int", Value: json.Number("4")},
	}}
	if got := projectIntegers(projection, s); got == nil || got.count != 3 || got.sum.Int64() != 12 {
		t.Fatal("stored projection was not planned")
	}
	runner := rowFixture(alignmentSource)
	rows := storedTestList(storedTestList(integer(2), integer(1)), storedTestList(integer(2), integer(1)), storedTestList(integer(1)))
	if got := runner.call(runner.global.get("pairs").(*stmt), []any{rows}); !equal(got, integer(3)) || runner.batch == nil {
		t.Fatal("stored nested rows did not use the equivalent batch plan")
	}
}
