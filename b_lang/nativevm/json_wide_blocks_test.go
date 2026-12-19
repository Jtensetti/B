package main

import (
	"fmt"
	"reflect"
	"strings"
	"testing"
)

func wideBlockFields(width int) []field {
	fields := make([]field, width)
	for i := range fields {
		fields[i] = field{Name: fmt.Sprintf("f%d", i), Type: "Int"}
	}
	return fields
}

func wideBlockRow(width, base int) string {
	values := make([]string, width)
	for i := range values {
		values[i] = fmt.Sprintf("\"f%d\":%d", i, base+i)
	}
	return "{" + strings.Join(values, ",") + "}"
}

func wideBlockRows(width, count int) []string {
	rows := make([]string, count)
	for i := range rows {
		rows[i] = wideBlockRow(width, i*100)
	}
	return rows
}

func wideBlockMachine(width int) *machine {
	return &machine{rules: 1, records: map[string][]field{
		"Wide": wideBlockFields(width),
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

func assertWideRow(t *testing.T, row *object, width, base int) {
	t.Helper()
	for i := 0; i < width; i++ {
		value, found := row.lookup(fmt.Sprintf("f%d", i))
		if !found || !equal(value, integer(base+i)) {
			t.Fatalf("field %d: got %v, found=%t", i, value, found)
		}
	}
}

func TestTypedJSONWideRecordBlocksDirect(t *testing.T) {
	for _, width := range []int{12, 13} {
		t.Run(fmt.Sprintf("width-%d", width), func(t *testing.T) {
			m := wideBlockMachine(width)
			source := wideBlockRows(width, 140)
			input := "[" + strings.Join(source, ",") + "]"
			rows, suffix, ok := m.scanTypedJSONRecords(input, "List[Wide]")
			if !ok || suffix != "" || len(rows) != len(source) {
				t.Fatalf("complete=%t suffix=%q rows=%d", ok, suffix, len(rows))
			}
			assertWideJSONMatches(t, m, input, "List[Wide]")
			if got := render(rows, "compact"); got != input {
				t.Fatalf("direct rows differ from canonical input: %q", got)
			}

			selected := rows[95].(*object)
			selected.set("f0", integer(-1))
			selected.set("extra", true)
			for _, index := range []int{94, 96, 113, 114, 139} {
				row := rows[index].(*object)
				assertWideRow(t, row, width, index*100)
				if _, found := row.lookup("extra"); found {
					t.Fatalf("row %d received another row's extension", index)
				}
			}

			bad := append([]string(nil), source...)
			last := width - 1
			bad[len(bad)-1] = strings.Replace(bad[len(bad)-1],
				fmt.Sprintf("\"f%d\":%d", last, 139*100+last),
				fmt.Sprintf("\"f%d\":true", last), 1)
			badInput := "[" + strings.Join(bad, ",") + "]"
			if _, _, complete := m.scanTypedJSONRecords(badInput, "List[Wide]"); complete {
				t.Fatal("late type error stayed on the direct record path")
			}
			assertWideJSONMatches(t, m, badInput, "List[Wide]")
		})
	}
}

func TestTypedJSONElevenFieldBlocksAreIndependent(t *testing.T) {
	const width = 11
	m := wideBlockMachine(width)
	source := wideBlockRows(width, 80)
	input := "[" + strings.Join(source, ",") + "]"
	rows, suffix, ok := m.scanTypedJSONRecords(input, "List[Wide]")
	if !ok || suffix != "" || render(rows, "compact") != input {
		t.Fatalf("complete=%t suffix=%q rows=%d", ok, suffix, len(rows))
	}

	selected := rows[64].(*object)
	copy := selected.copy()
	selected.set("f0", integer(-1))
	selected.set("extra", true)
	assertWideRow(t, copy, width, 64*100)
	if _, found := copy.lookup("extra"); found {
		t.Fatal("copied row received the original row's extension")
	}
	for _, index := range []int{63, 65, 66, 79} {
		assertWideRow(t, rows[index].(*object), width, index*100)
	}
	assertWideJSONMatches(t, m, input, "List[Wide]")
	if got := render(rows, "compact"); got == input {
		t.Fatal("mutation of returned rows was not observable")
	}
	if got := render(copy, "compact"); got != source[64] {
		t.Fatalf("copied row changed: %q", got)
	}
	if _, found := rows[65].(*object).lookup("extra"); found {
		t.Fatal("extension leaked into an adjacent row")
	}
}

func TestTypedJSONWideRecordBlocksNestedDocument(t *testing.T) {
	const width = 13
	m := wideBlockMachine(width)
	source := wideBlockRows(width, 68)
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
	selected := items[64].(*object)
	selected.set("f0", integer(-1))
	selected.set("extra", true)
	for _, index := range []int{63, 65, 66, 67} {
		row := items[index].(*object)
		assertWideRow(t, row, width, index*100)
		if _, found := row.lookup("extra"); found {
			t.Fatalf("row %d received another row's extension", index)
		}
	}

	bad := append([]string(nil), source...)
	bad[len(bad)-1] = strings.Replace(
		bad[len(bad)-1], fmt.Sprintf("\"f12\":%d", 67*100+12), "\"f12\":false", 1)
	badInput := "{\"rows\":[" + strings.Join(bad, ",") + "],\"label\":\"ok\"}"
	if _, ok := m.scanTypedJSONDocument(badInput, "Envelope"); ok {
		t.Fatal("late nested type error stayed on the typed document path")
	}
	assertWideJSONMatches(t, m, badInput, "Envelope")
}

func TestTypedJSONWideBlockRetainsAtMost247Cells(t *testing.T) {
	if !typedJSONBlockWidth(11) || !typedJSONBlockWidth(12) || !typedJSONBlockWidth(13) ||
		typedJSONBlockWidth(0) || typedJSONBlockWidth(5) || typedJSONBlockWidth(14) {
		t.Fatal("unexpected batched record widths")
	}
	keys := make([]string, 13)
	for i := range keys {
		keys[i] = fmt.Sprintf("f%d", i)
	}
	var blocks typedJSONRowBlocks
	rows := make([]*object, 64)
	for i := range rows {
		rows[i] = blocks.newRow(keys)
		rows[i].setTyped(0, integer(i))
	}
	if blocks.thirteen.size != 19 || blocks.thirteen.size*13 > 247 {
		t.Fatalf("wide block holds %d rows (%d cells)", blocks.thirteen.size, blocks.thirteen.size*13)
	}
	eleven := blocks.newRow(keys[:11:11])
	twelve := blocks.newRow(keys[:12:12])
	if len(eleven.slots()) != 11 || len(twelve.slots()) != 12 ||
		reflect.ValueOf(eleven.storage).Elem().Len() != 13 ||
		reflect.ValueOf(twelve.storage).Elem().Len() != 13 {
		t.Fatal("eleven- or twelve-field row did not use the bounded wide lane")
	}
	rows[50].setTyped(0, integer(-1))
	for _, index := range []int{49, 51, 63} {
		if !equal(rows[index].value(0), integer(index)) {
			t.Fatalf("block-boundary mutation leaked into row %d", index)
		}
	}
}
