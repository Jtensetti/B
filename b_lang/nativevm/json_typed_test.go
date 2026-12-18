package main

import (
	"fmt"
	"math"
	"math/big"
	"reflect"
	"strings"
	"testing"
)

func typedJSONTestMachine() *machine {
	return &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Int"}, {Name: "status", Type: "Text"}},
	}}
}

func jsonObservation(run func() any) (out, diagnostic string) {
	defer func() {
		if p := recover(); p != nil {
			if f, ok := p.(fault); ok {
				diagnostic = f.msg
			} else {
				panic(p)
			}
		}
	}()
	return render(run(), "compact"), ""
}

func assertTypedJSONMatches(t *testing.T, m *machine, input string) {
	t.Helper()
	got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Entry]") })
	want, wantErr := jsonObservation(func() any { return m.guard(parseJSON(input), "List[Entry]") })
	if got != want || gotErr != wantErr {
		t.Errorf("input %q: got %q / %q, wanted %q / %q", input, got, gotErr, want, wantErr)
	}
}

func TestTypedJSONFastAndFallback(t *testing.T) {
	m := typedJSONTestMachine()
	cases := []struct {
		input string
		fast  bool
	}{
		{`[]`, true},
		{" \t[ { \"amount\" : -9223372036854775808, \"status\":\"pågår🐝\"} ]\r\n", true},
		{`[{"amount":9223372036854775807,"status":"settled"},{"amount":-0,"status":"pending"}]`, true},
		{`[{"amount":9223372036854775808,"status":"settled"}]`, true},
		{`[{"status":"paid","amount": -1844674407370955161618450}]`, true},
		{`[{"amount":18446744073709551616.0,"status":"settled"}]`, false},
		{`[{"amount":18446744073709551616e1,"status":"settled"}]`, false},
		{`[{"amount":018446744073709551616,"status":"settled"}]`, false},
		{`[{"status":"settled","amount":42}]`, true},
		{`[{"amount":11,"amount":42,"status":"settled"}]`, false},
		{`[{"status":"settled","status":"pending"}]`, false},
		{`[{"status":"settled","unknown":42}]`, false},
		{`[{"amount":1,"status":"settled","extra":0}]`, false},
		{`[{"amount":0,"status":"p\u0065nding"}]`, true},
		{`[{"amount":true,"status":"pending"}]`, false},
		{`[{"amount":1.0,"status":"settled"}]`, false},
		{`[{"amount":1e1,"status":"settled"}]`, false},
		{`[{"amount":01,"status":"settled"}]`, false},
		{`[{"amount":1}]`, false},
		{`[{"amount":1,"status":"settled"},]`, false},
		{`[] []`, false},
		{`[`, false},
		{"[{\"amount\":1,\"status\":\"\xff\"}]", false},
	}
	for _, c := range cases {
		if _, _, ok := m.scanTypedJSONRecords(c.input, "List[Entry]"); ok != c.fast {
			t.Errorf("unexpected fast-path eligibility for %q", c.input)
		}
		assertTypedJSONMatches(t, m, c.input)
	}
}

func TestTypedJSONEscapedKeysAndText(t *testing.T) {
	m := typedJSONTestMachine()
	cases := []struct {
		input string
		fast  bool
	}{
		{`[{"amou\u006et":7,"status":"a\\b\"c"},{"amount":42,"status":"\ud83d\udc1d"}]`, true},
		{`[{"amount":7,"status":"\ud800"},{"amount":42,"status":"x\/y\t"}]`, true},
		{`[{"amou\u006et":7,"amount":42,"status":"settled"}]`, false},
		{`[{"amount":7,"status":"\x20"},{"amount":42,"status":"settled"}]`, false},
		{`[{"amount":7,"status":"unfinished\`, false},
	}
	for _, c := range cases {
		if _, _, got := m.scanTypedJSONRecords(c.input, "List[Entry]"); got != c.fast {
			t.Errorf("unexpected fast-path eligibility for %q", c.input)
		}
		assertTypedJSONMatches(t, m, c.input)
	}
}

func TestTypedJSONSimpleEscapesMatchCanonicalReader(t *testing.T) {
	m := typedJSONTestMachine()
	for _, note := range []string{
		`"quote: \"; slash: \/; backslash: \\" `,
		`"\b\f\n\r\t"`,
		`"🐝\nsvenska"`,
		`"\n\ud83d\udc1d\t"`,
		`"\uD800\n"`,
		"\"invalid " + string([]byte{0xff}) + "\\n\"",
		"\"invalid \\n" + string([]byte{0xff}) + "\"",
		"\"invalid\n\\t\"",
		`"\q"`,
		`"unterminated\`,
		`"\n` + strings.Repeat("🐝", 128) + `\t"`,
	} {
		t.Run(fmt.Sprintf("%q", note), func(t *testing.T) {
			assertTypedJSONMatches(t, m, `[{"amount":7,"status":`+note+`}]`)
		})
	}
}

func FuzzTypedJSONEscapedText(f *testing.F) {
	for _, body := range []string{
		`head\nfoot`, `head\n\ud83d\udc1d`, `\uD800\t`, `\/`, `\q`,
		"🐝\\t" + string([]byte{0xff}), strings.Repeat("x", 256) + `\t`,
	} {
		f.Add(body)
	}
	m := typedJSONTestMachine()
	f.Fuzz(func(t *testing.T, body string) {
		assertTypedJSONMatches(t, m, `[{"amount":7,"status":"start\n`+body+`"}]`)
	})
}

func FuzzTypedJSON(f *testing.F) {
	for _, seed := range []string{
		`[{"amount":0,"status":"settled"}]`, `[]`,
		`[{"amount": -9223372036854775809, "status": "settled"},{"amount":18446744073709551615,"status":"pending"}]`,
		`[{"amount":9223372036854775808e0,"status":"settled"}]`,
		`[{"status":"pågår🐝","amount":0}]`, `[{"amount":1,"status":"\u0061"}]`,
		`[{"amount":7,"status":"settled"},{"status":"pending","amount":42}]`,
		`[{"amount":7,"status":"settled"},]`,
	} {
		f.Add(seed)
	}
	m := typedJSONTestMachine()
	f.Fuzz(func(t *testing.T, input string) {
		assertTypedJSONMatches(t, m, input)
	})
}

func TestTypedJSONResumesWithCanonicalSuffix(t *testing.T) {
	m := typedJSONTestMachine()
	const first = `[{"amount":7,"status":"settled"},`
	for _, tail := range []string{
		`{"status":"p\u0065nding","amount":42,"extra":null}]`,
		`{"amount":11,"amount":42,"status":"settled"}]`,
		`{"amount":9223372036854775808,"status":"escaped \u0074ext","extra":null}]`,
		`{"amount":"wrong type","status":"pending"},`,
		`{"amount":"wrong type","status":"pending"}]`,
		`{"status":"p\u0065nding","amount":42,"extra":null}] []`,
		`]`,
	} {
		input := first + tail
		rows, suffix, complete := m.scanTypedJSONRecords(input, "List[Entry]")
		if complete || len(rows) != 1 || suffix != tail {
			t.Errorf("wrong continuation for %q: rows=%d suffix=%q complete=%t", input, len(rows), suffix, complete)
		}
		assertTypedJSONMatches(t, m, input)
	}
}

func TestTypedJSONBool(t *testing.T) {
	m := &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Int"}, {Name: "active", Type: "Bool"}},
	}}
	for _, test := range []struct {
		input string
		fast  bool
	}{
		{`[{"amount":1,"active":true},{"amount":-1,"active": false}]`, true},
		{`[{"amount":1,"active":truefalse}]`, false},
		{`[{"amount":1,"active":fals}]`, false},
		{`[{"amount":1,"active":"true"}]`, false},
		{`[{"amount":1,"active":null}]`, false},
		{`[{"amount":1,"active":0}]`, false},
		{`[{"amount":1,"active":true},{"active":false,"amount":2}]`, true},
		{`[{"amount":1,"active":true},{"amount":7,"active":true,"active":false}]`, false},
		{`[{"amount":1,"active":true},{"amount":7,"active":falseX}]`, false},
		{`[{"amount":1,"active":true},]`, false},
	} {
		if _, _, ok := m.scanTypedJSONRecords(test.input, "List[Entry]"); ok != test.fast {
			t.Errorf("wrong fast-path result for %q: %t", test.input, ok)
		}
		assertTypedJSONMatches(t, m, test.input)
	}
}

func FuzzTypedJSONBool(f *testing.F) {
	for _, seed := range []string{
		`[{"amount":1,"active":true},{"amount":2,"active":false}]`,
		`[{"amount":1,"active":true},{"active":false,"amount":2}]`,
		`[{"amount":1,"active":true},{"amount":2,"active":falseX}]`,
		`[{"amount":1,"active":true},]`,
	} {
		f.Add(seed)
	}
	m := &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Int"}, {Name: "active", Type: "Bool"}},
	}}
	f.Fuzz(func(t *testing.T, input string) {
		assertTypedJSONMatches(t, m, input)
	})
}

func TestTypedJSONAllThreeFieldOrders(t *testing.T) {
	m := &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "amount", Type: "Int"}, {Name: "active", Type: "Bool"}, {Name: "status", Type: "Text"}},
	}}
	fields := []string{`"amount":-2`, `"active":true`, `"status":"settled"`}
	for _, order := range [][3]int{{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}} {
		input := `[{` + fields[order[0]] + "," + fields[order[1]] + "," + fields[order[2]] + `}]`
		if _, _, ok := m.scanTypedJSONRecords(input, "List[Entry]"); !ok {
			t.Errorf("eligible permutation fell back: %s", input)
		}
		assertTypedJSONMatches(t, m, input)
	}
}

func TestTypedJSONInlineRecordSemantics(t *testing.T) {
	m := typedJSONTestMachine()
	rows := m.decodeTypedJSON(`[{"status":"paid","amount":7},{"amount":8,"status":"pending"}]`, "List[Entry]").([]any)
	first, second := rows[0].(*object), rows[1].(*object)
	if first.slots() == nil || second.slots() == nil {
		t.Fatal("expected dense rows without a hash table")
	}
	canonical := m.guard(parseJSON(`[{"status":"paid","amount":7}]`), "List[Entry]").([]any)[0]
	if !equal(first, canonical) || !equal(canonical, first) {
		t.Fatal("equality differed by internal representation")
	}
	if v, ok := first.lookup("absent"); ok || v != nil {
		t.Fatal("unexpected key")
	}
	copied := first.copy()
	copied.set("amount", integer(11))
	first.set("seen", true)
	if got := render(first, "compact"); got != `{"amount":7,"status":"paid","seen":true}` {
		t.Fatal(got)
	}
	if got := render(copied, "compact"); got != `{"amount":11,"status":"paid"}` {
		t.Fatal(got)
	}
	if got := render(second, "compact"); got != `{"amount":8,"status":"pending"}` {
		t.Fatal(got)
	}
	wide := newTypedObject([]string{"a", "b", "c", "d", "e"})
	wide.setTyped(4, integer(7))
	if len(wide.slots()) != 5 || wide.value(4).(interface{ String() string }).String() != "7" {
		t.Fatal("wide typed record should use dense cells")
	}
}

func TestTypedJSONSmallRecordWidths(t *testing.T) {
	var blocks typedJSONRowBlocks
	keys := []string{"a", "b", "c", "d"}
	for i := 0; i < 130; i++ {
		for n := 1; n <= len(keys); n++ {
			row := blocks.newRow(keys[:n:n])
			row.setTyped(n-1, true)
			copy := row.copy()
			for _, o := range []*object{row, copy} {
				if got := reflect.ValueOf(o.storage).Elem().Len(); got != n {
					t.Fatalf("%d fields reserved %d cells", n, got)
				}
			}
			row.set("extra", false)
			if row.value(n-1) != true || copy.value(n-1) != true || len(copy.keys) != n {
				t.Fatal("extension changed a field or its copy")
			}
		}
	}
}

func TestTypedJSONTextReusePreservesCanonicalValues(t *testing.T) {
	m := typedJSONTestMachine()
	statuses := []string{"settled", "", "pågår🐝", "settled",
		strings.Repeat("x", 65), "pågår🐝", "pending", "settled"}
	for i := 0; i < 32; i++ {
		statuses = append(statuses, fmt.Sprintf("unique-%d", i))
	}
	statuses = append(statuses, "settled", "", "pågår🐝")
	rows := make([]string, len(statuses))
	for i, value := range statuses {
		if i%2 == 0 {
			rows[i] = fmt.Sprintf(`{"amount":%d,"status":%q}`, i, value)
		} else {
			rows[i] = fmt.Sprintf(`{"status":%q,"amount":%d}`, value, i)
		}
	}
	fast := "[" + strings.Join(rows, ",") + "]"
	if _, _, ok := m.scanTypedJSONRecords(fast, "List[Entry]"); !ok {
		t.Fatal("expected ordinary text to stay on the typed fast path")
	}
	assertTypedJSONMatches(t, m, fast)
	// The canonical suffix must agree even after earlier values were reused.
	rows[len(rows)-1] = `{"amount":42,"status":"sett\u006ced"}`
	assertTypedJSONMatches(t, m, "["+strings.Join(rows, ",")+"]")
}

func TestTypedJSONRowBlocksDoNotAliasValuesOrSchemaWrites(t *testing.T) {
	m := typedJSONTestMachine()
	rows := make([]string, 201)
	for i := range rows {
		rows[i] = fmt.Sprintf(`{"status":"queue","amount":%d}`, i)
	}
	input := "[" + strings.Repeat(" ", typedJSONBlockThreshold) + strings.Join(rows, ",") + "]"
	assertTypedJSONMatches(t, m, input)
	items := m.decodeTypedJSON(input, "List[Entry]").([]any)
	for i, item := range items {
		row := item.(*object)
		amount, found := row.lookup("amount")
		if !found || !equal(amount, integer(i)) {
			t.Fatalf("row %d lost its value", i)
		}
	}
	selected := items[64].(*object)
	selected.set("note", "edited")
	selected.set("amount", integer(-1))
	for _, i := range []int{63, 65, 66, 128, 200} {
		row := items[i].(*object)
		amount, _ := row.lookup("amount")
		if _, widened := row.lookup("note"); widened || !equal(amount, integer(i)) {
			t.Fatalf("edit leaked into row %d", i)
		}
	}
}

func TestTypedJSONIntBlocksPreserveEachValue(t *testing.T) {
	var blocks typedJSONIntBlocks
	exact := []int64{0, math.MinInt64, -9007199254740993, -1, 1, 9007199254740993, math.MaxInt64}
	values := make([]*big.Int, 0, 1000)
	for i := 0; i < cap(values); i++ {
		values = append(values, blocks.next(exact[i%len(exact)]))
	}
	for i, value := range values {
		want := exact[i%len(exact)]
		if !value.IsInt64() || value.Int64() != want {
			t.Fatalf("slot %d: got %s, want %d", i, value, want)
		}
		probe := arithmetic("add", value, big.NewInt(1)).(*big.Int)
		if probe.Cmp(new(big.Int).Add(big.NewInt(want), big.NewInt(1))) != 0 || value.Int64() != want {
			t.Fatalf("slot %d: arithmetic changed input or rounded its value", i)
		}
	}
	// No integer shares its backing word with another live parsed value.
	values[1].SetInt64(17)
	if values[1+len(exact)].Int64() != exact[1] {
		t.Fatal("updating one value aliases another")
	}
}

func TestTypedJSONLargeSignedValuesAndCanonicalSuffix(t *testing.T) {
	m := typedJSONTestMachine()
	prefix := "[" + strings.Repeat(
		`{"amount":-9223372036854775808,"status":"settled"},{"status":"pending","amount":9223372036854775807},`, 23000)
	if len(prefix) < typedJSONBlockThreshold {
		t.Fatal("fixture no longer enters the batched path")
	}
	for _, final := range []string{
		`{"amount":-9007199254740993,"status":"pending"}]`,
		`{"amount":9223372036854775808,"status":"settled"}]`,
		`{"amount":"wrong","status":"pending"}]`,
	} {
		input := prefix + final
		got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Entry]") })
		want, wantErr := jsonObservation(func() any { return m.guard(parseJSON(input), "List[Entry]") })
		if got != want || gotErr != wantErr {
			t.Fatalf("large input ending in %s differed from the canonical parser", final)
		}
	}
}

func assertTypedJSONIntsMatch(t *testing.T, input string) {
	t.Helper()
	m := &machine{rules: 1}
	const wantType = "List[Int]"
	got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, wantType) })
	want, wantErr := jsonObservation(func() any { return m.guard(parseJSON(input), wantType) })
	if got != want || gotErr != wantErr {
		t.Errorf("input %q: got %q / %q, wanted %q / %q", input, got, gotErr, want, wantErr)
	}
}

func TestTypedJSONIntsFastAndFallback(t *testing.T) {
	cases := []struct {
		input string
		fast  bool
	}{
		{`[]`, true},
		{" \t[0, -0, -9223372036854775808, 9007199254740993, 9223372036854775807]\r\n", true},
		{`[1,9223372036854775808,-9223372036854775809,2]`, true},
		{`[1,1.0,2]`, false},
		{`[1,2e0,3]`, false},
		{`[1,01,2]`, false},
		{`[1,"2"]`, false},
		{`[1,null]`, false},
		{`[1,true]`, false},
		{`[1,[]]`, false},
		{`[1,]`, false},
		{`[1`, false},
		{`[1] []`, false},
		{`{"x":1}`, false},
	}
	for _, test := range cases {
		if _, ok := scanTypedJSONInts(test.input); ok != test.fast {
			t.Errorf("unexpected fast-path eligibility for %q", test.input)
		}
		assertTypedJSONIntsMatch(t, test.input)
	}
	assertTypedJSONIntsMatch(t, "["+strings.Repeat("0,255,-1,9007199254740993,", 1024)+"1]")
}

func FuzzTypedJSONInts(f *testing.F) {
	for _, seed := range []string{
		`[]`, `[0,255,-1,9007199254740993]`, `[1,9223372036854775808]`, `[0,1e1]`, `[1,]`, `[1] []`,
	} {
		f.Add(seed)
	}
	f.Fuzz(func(t *testing.T, input string) {
		assertTypedJSONIntsMatch(t, input)
	})
}

func observeFloatJSON(run func() any) (out []any, diagnostic string) {
	defer func() {
		if p := recover(); p != nil {
			if f, ok := p.(fault); ok {
				diagnostic = f.msg
			} else {
				panic(p)
			}
		}
	}()
	return run().([]any), ""
}

func assertFloatJSONMatches(t *testing.T, input string, rules int) {
	t.Helper()
	m := &machine{rules: rules}
	const typ = "List[Float]"
	got, err := observeFloatJSON(func() any { return m.decodeTypedJSON(input, typ) })
	want, wantErr := observeFloatJSON(func() any { return m.guardOwnedJSON(parseJSON(input), typ) })
	if err != wantErr || len(got) != len(want) {
		t.Fatalf("%q (rules %d): decoded %d values / %q, want %d / %q",
			input, rules, len(got), err, len(want), wantErr)
	}
	for i, w := range want {
		switch v := w.(type) {
		case float64:
			f, ok := got[i].(float64)
			if !ok || math.Float64bits(f) != math.Float64bits(v) {
				t.Fatalf("%q (rules %d) item %d: got %T %v, want Float %v", input, rules, i, got[i], got[i], v)
			}
		case *big.Int:
			n, ok := got[i].(*big.Int)
			if !ok || n.Cmp(v) != 0 {
				t.Fatalf("%q (rules %d) item %d: got %T %v, want Int %v", input, rules, i, got[i], got[i], v)
			}
		default:
			t.Fatalf("unexpected canonical type %T", v)
		}
	}
}

func TestTypedFloatJSONFastAndCanonicalBoundary(t *testing.T) {
	cases := []struct {
		input string
		fast  bool
	}{
		{" \t[ ]\r\n", true},
		{`[0,-0,0.0,-0.0,0e0,-0E-9999,3.141592653589793]`, true},
		{`[4.9406564584124654e-324,-0.01e-500,1.7976931348623157E+308]`, true},
		{`[-9223372036854775808,9223372036854775807,9007199254740993,-9007199254740993]`, true},
		{`[9223372036854775808,-9223372036854775809]`, false},
		{`[1.7976931348623159e308]`, false},
		{`[012]`, false}, {`[-.5]`, false}, {`[0.]`, false},
		{`[1e++3]`, false}, {`[1e]`, false}, {`[1_000.0]`, false},
		{`[0x1p0]`, false}, {`[1.0,]`, false}, {`[1.0] []`, false},
		{`[1.0,"2.0"]`, false}, {`[1.0,null]`, false}, {`[true]`, false},
		{`{}`, false}, {`[[]]`, false}, {`[Infinity]`, false},
	}
	for _, c := range cases {
		if _, ok := scanTypedJSONFloats(c.input); ok != c.fast {
			t.Errorf("unexpected fast-path eligibility for %q", c.input)
		}
		for _, rules := range []int{1, 2, 3} {
			assertFloatJSONMatches(t, c.input, rules)
		}
	}
}

func FuzzTypedFloatJSON(f *testing.F) {
	for _, seed := range []string{
		`[0,-0,-0.0,-0e100]`, `[-9223372036854775808,9223372036854775808]`,
		`[1e-9999,-1.7976931348623159E308]`, `[-01.0,2.4e-]`, `[null,true]`, `[0.0]`, `[]`,
	} {
		f.Add(seed)
	}
	f.Fuzz(func(t *testing.T, input string) {
		assertFloatJSONMatches(t, input, 3)
	})
}

func TestTypedJSONLargeRowReservationKeepsLateRowsAndFallback(t *testing.T) {
	m := typedJSONTestMachine()
	const first = `{"amount":7,"status":"settled"}`
	const last = `{"status":"late","amount":9223372036854775808}`
	const rowsCount = 140000
	prefix := "[" + strings.Repeat(first+",", rowsCount-1)
	rows, tail, ok := m.scanTypedJSONRecords(prefix+last+"]", "List[Entry]")
	if !ok || tail != "" || len(rows) != rowsCount {
		t.Fatalf("complete=%t remaining=%d rows=%d", ok, len(tail), len(rows))
	}
	want := `{"amount":9223372036854775808,"status":"late"}`
	if got := render(rows[rowsCount-1], "compact"); got != want {
		t.Fatalf("last row: got %q; want %q", got, want)
	}

	for _, lastRow := range []string{
		`{"amount":"wrong type","status":"late"}]`,
		`{"amount":42,"status":"pending","extra":null}]`,
	} {
		input := prefix + lastRow
		got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Entry]") })
		want, wantErr := jsonObservation(func() any { return m.guard(parseJSON(input), "List[Entry]") })
		if got != want || gotErr != wantErr {
			t.Fatalf("late row %q changed result or error: %d / %q vs %d / %q", lastRow, len(got), gotErr, len(want), wantErr)
		}
	}
	maximum := int(^uint(0) >> 1)
	if got := typedJSONEstimatedRows(typedJSONReserveAfter, 1000000, maximum); got != typedJSONReserveLimit {
		t.Fatalf("estimated allocation must be bounded and not overflow, got %d", got)
	}
}

func TestTypedJSONTextListMatchesCanonicalDecoder(t *testing.T) {
	for _, input := range []string{
		`[]`, ` ["one","Malmö","🐝","", "file\\path", "line\nbreak", "\uD83D\uDC1D", "\uD800"] `,
		`["qu\"ote","slash\/","back\b","form\f","return\r","tab\t"]`,
		`["ok", 1]`, `["ok",null]`, `["ok",{}]`, `["ok",]`, `["ok"]true`, `["ok","bad\x"]`,
		"[\"invalid\xff\"]", "[\"unescaped\t\"]", "[\"unterminated",
		"[" + strings.Repeat("\"manifest/build-output.json\",", 100000) + "\"last\"]",
	} {
		m := &machine{}
		got, gotErr := jsonObservation(func() any { return m.decodeTypedJSON(input, "List[Text]") })
		want, wantErr := jsonObservation(func() any { return m.guardOwnedJSON(parseJSON(input), "List[Text]") })
		if got != want || gotErr != wantErr {
			t.Fatalf("input prefix %q: mismatch (got %s, want %s)", input[:min(len(input), 64)], gotErr, wantErr)
		}
	}
}

func TestTypedJSONMatchingKeyPrefixDoesNotChangeNames(t *testing.T) {
	m := &machine{rules: 1, records: map[string][]field{
		"Entry": {{Name: "a", Type: "Int"}, {Name: "amount", Type: "Int"}, {Name: "år", Type: "Text"}},
	}}
	for _, input := range []string{
		`[{"a":1,"amount":42,"år":"pågår🐝"}]`,
		`[{"\u00e5r":"pågår🐝","amount":42,"a":1}]`,
		`[{"a" :1, "amount" :42, "år" : "pågår🐝"}]`,
		`[{"a":1,"amount":42,"år":"pågår🐝","\u0061":2}]`,
		`[{"amount":42,"aa":1,"år":"pågår🐝"}]`,
		`[{"a":1,"amount"x:42,"år":"pågår🐝"}]`,
		`[{"a":1,"amount":42,"år":"pågår🐝"},]`,
		`[{"a":1,"amount":42,"år":"pågår🐝"}] []`,
	} {
		assertTypedJSONMatches(t, m, input)
	}
}
