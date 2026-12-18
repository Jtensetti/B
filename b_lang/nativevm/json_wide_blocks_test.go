package main

import (
	"fmt"
	"reflect"
	"strings"
	"testing"
)

func wideBlockFields() []field {
	fields := make([]field, 12)
	for i := range fields {
		fields[i] = field{Name: fmt.Sprintf("f%d", i), Type: "Int"}
	}
	return fields
}

func wideBlockRow(base int) string {
	values := make([]string, 12)
	for i := range values {
		values[i] = fmt.Sprintf("\"f%d\":%d", i, base+i)
	}
	return "{" + strings.Join(values, ",") + "}"
}

func wideBlockRows(count int) []string {
	rows := make([]string, count)
	for i := range rows {
		rows[i] = wideBlockRow(i * 100)
	}
	return rows
}

func wideBlockMachine() *machine {
	return &machine{rules: 1, records: map[string][]field{
		"Wide": wideBlockFields(),
		"Envelope": {
			{Name: "rows", Type: "List[Wide]"},
			{Name: "label", Type: "Text"},
		},
	}}
}

func assertWideJSONMatches(t *testing.T, m *machine, input, typ string) {
	t.Helper()
	got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, typ) })
	want, wantErr := jsonObservation(func() any { return m.guardOwnedJSON(parseJSON(input), typ) })
	if got != want || gotErr != wantErr {
		t.Fatalf("got %q / %q, wanted %q / %q", got, gotErr, want, wantErr)
	}
}

func assertWideRow(t *testing.T, row *object, base int) {
	t.Helper()
	for i := 0; i < 12; i++ {
		value, found := row.lookup(fmt.Sprintf("f%d", i))
		if !found || !equal(value, integer(base+i)) {
			t.Fatalf("field %d: got %v, found=%t", i, value, found)
		}
	}
}

func TestTypedJSONWideRecordBlocksDirect(t *testing.T) {
	m := wideBlockMachine()
	source := wideBlockRows(140)
	input := "[" + strings.Join(source, ",") + "]"
	rows, suffix, ok := m.scanTypedJSONRecords(input, "List[Wide]")
	if !ok || suffix != "" || len(rows) != len(source) {
		t.Fatalf("complete=%t suffix=%q rows=%d", ok, suffix, len(rows))
	}
	assertWideJSONMatches(t, m, input, "List[Wide]")
	if got := render(rows, "compact"); got != input {
		t.Fatalf("direct rows differ from canonical input: %q", got)
	}

	items := rows
	selected := items[95].(*object)
	selected.set("f0", integer(-1))
	selected.set("extra", true)
	for _, index := range []int{94, 96, 115, 116, 139} {
		row := items[index].(*object)
		assertWideRow(t, row, index*100)
		if _, found := row.lookup("extra"); found {
			t.Fatalf("row %d received another row's extension", index)
		}
	}

	bad := append([]string(nil), source...)
	bad[len(bad)-1] = strings.Replace(
		bad[len(bad)-1], fmt.Sprintf("\"f11\":%d", 139*100+11), "\"f11\":true", 1)
	badInput := "[" + strings.Join(bad, ",") + "]"
	if _, _, complete := m.scanTypedJSONRecords(badInput, "List[Wide]"); complete {
		t.Fatal("late type error stayed on the direct record path")
	}
	assertWideJSONMatches(t, m, badInput, "List[Wide]")
}

func TestTypedJSONWideRecordBlocksNestedDocument(t *testing.T) {
	m := wideBlockMachine()
	source := wideBlockRows(68)
	input := "{\"rows\":[" + strings.Join(source, ",") + "],\"label\":\"ok\"}"
	if _, ok := m.scanTypedJSONDocument(input, "Envelope"); !ok {
		t.Fatal("eligible nested document fell back")
	}
	assertWideJSONMatches(t, m, input, "Envelope")

	doc := m.decodeTypedJSON(input, "Envelope").(*object)
	raw, found := doc.lookup("rows")
	if !found {
		t.Fatal("missing rows")
	}
	items := raw.([]any)
	selected := items[31].(*object)
	selected.set("f0", integer(-1))
	selected.set("extra", true)
	for _, index := range []int{30, 32, 51, 52, 67} {
		row := items[index].(*object)
		assertWideRow(t, row, index*100)
		if _, found := row.lookup("extra"); found {
			t.Fatalf("row %d received another row's extension", index)
		}
	}

	bad := append([]string(nil), source...)
	bad[len(bad)-1] = strings.Replace(
		bad[len(bad)-1], fmt.Sprintf("\"f11\":%d", 67*100+11), "\"f11\":false", 1)
	badInput := "{\"rows\":[" + strings.Join(bad, ",") + "],\"label\":\"ok\"}"
	if _, ok := m.scanTypedJSONDocument(badInput, "Envelope"); ok {
		t.Fatal("late nested type error stayed on the typed document path")
	}
	assertWideJSONMatches(t, m, badInput, "Envelope")
}

func TestTypedJSONWideBlockRetainsAtMost252Cells(t *testing.T) {
	if !typedJSONBlockWidth(11) || !typedJSONBlockWidth(12) ||
		typedJSONBlockWidth(0) || typedJSONBlockWidth(5) || typedJSONBlockWidth(13) {
		t.Fatal("unexpected batched record widths")
	}
	keys := make([]string, 12)
	for i := range keys {
		keys[i] = fmt.Sprintf("f%d", i)
	}
	var blocks typedJSONRowBlocks
	rows := make([]*object, 64)
	for i := range rows {
		rows[i] = blocks.newRow(keys)
		rows[i].setTyped(0, integer(i))
	}
	if blocks.twelve.size != 21 || blocks.twelve.size*12 > 252 {
		t.Fatalf("wide block holds %d rows (%d cells)", blocks.twelve.size, blocks.twelve.size*12)
	}
	eleven := blocks.newRow(keys[:11:11])
	if len(eleven.slots()) != 11 || reflect.ValueOf(eleven.storage).Elem().Len() != 12 {
		t.Fatal("eleven-field row did not use the bounded twelve-cell lane")
	}
	rows[52].setTyped(0, integer(-1))
	for _, index := range []int{51, 53, 63} {
		if !equal(rows[index].value(0), integer(index)) {
			t.Fatalf("block-boundary mutation leaked into row %d", index)
		}
	}
}
