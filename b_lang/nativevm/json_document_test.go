package main

import (
	"fmt"
	"strings"
	"testing"
	"unsafe"
)

func documentTestMachine() *machine {
	return &machine{rules: 1, records: map[string][]field{
		"Batch": {{"items", "List[Item]"}, {"title", "Text"}},
		"Item":  {{"n", "Int"}, {"path", "List[Int]"}, {"active", "Bool"}, {"tags", "List[Text]"}, {"meta", "Meta"}},
		"Meta":  {{"value", "Text"}, {"flags", "List[List[Bool]]"}},
	}}
}

func checkDocumentJSON(t *testing.T, m *machine, input string) {
	t.Helper()
	got, err := jsonObservation(func() any { return m.decodeTypedJSON(input, "Batch") })
	want, wantErr := jsonObservation(func() any { return m.guardOwnedJSON(parseJSON(input), "Batch") })
	if got != want || err != wantErr {
		t.Errorf("input %q: got %q / %q, wanted %q / %q", input, got, err, want, wantErr)
	}
}

const documentRow = `{"n":-9223372036854775809,"path":[1,-0,18446744073709551616],"active":true,"tags":["å","\ud83d\udc1d"],"meta":{"value":"a\nb","flags":[[],[true,false]]}}`

func TestDocumentJSON(t *testing.T) {
	m := documentTestMachine()
	for _, input := range []string{
		`{"title":"","items":[]}`,
		`{"items":[` + strings.Repeat(documentRow+",", 200) + documentRow + `],"title":"🐝"}`,
		`{"titl\u0065":"\ud800", "items": [ {"tags":[],"active":false,"path":[],"meta":{"flags":[],"value":"ä"},"n":0} ] }`,
	} {
		if _, ok := m.scanTypedJSONDocument(input, "Batch"); !ok {
			t.Fatalf("missed eligible document %.120s", input)
		}
		checkDocumentJSON(t, m, input)
	}
	prefix := `{"items":[` + documentRow + ","
	for _, row := range []string{
		`{}`, `null`, `{"unknown":0}`, `{"n":1,"\u006e":2}`,
		strings.Replace(documentRow, `"n":`, `"n":1,"n":`, 1),
		strings.Replace(documentRow, `"n":`, `"extra":1,"n":`, 1),
		strings.Replace(documentRow, "1,-0", "01,-0", 1),
		strings.Replace(documentRow, "1,-0", "1.0,-0", 1),
		strings.Replace(documentRow, "1,-0", "1e2,-0", 1),
		strings.Replace(documentRow, "1,-0", "1,", 1),
		strings.Replace(documentRow, `"å"`, `"\q"`, 1),
		strings.Replace(documentRow, "true", "truefalse", 1),
		strings.Replace(documentRow, "true", "null", 1),
		strings.Replace(documentRow, "false", "0", 1),
		strings.Replace(documentRow, "false", "false,", 1),
	} {
		input := prefix + row + `],"title":"test"}`
		if _, ok := m.scanTypedJSONDocument(input, "Batch"); ok {
			t.Errorf("should defer to canonical reader for %q", row)
		}
		checkDocumentJSON(t, m, input)
		checkDocumentJSON(t, m, input+"!") // trailing syntax errors take precedence over bad field types
	}
}

func TestDocumentJSONSchemaLimits(t *testing.T) {
	m := documentTestMachine()
	names := []string{"Int", "Any", "Float", "Color", "Enum", "Loop", "Repeated", "Broken", "Huge", "BadList"}
	for _, name := range names {
		m.records[name] = []field{{"value", "Int"}}
	}
	m.preview = true
	m.enums = map[string]map[string][]field{"Enum": {}}
	m.records["Loop"] = []field{{"nodes", "List[Loop]"}}
	m.records["Repeated"] = []field{{"n", "Int"}, {"n", "Int"}}
	m.records["Broken"] = []field{{"n", "List[Int"}}
	m.records["BadList"] = []field{{"n", "List[Int,Text]"}}
	m.records["Huge"] = make([]field, 33)
	for _, name := range names {
		m.records["Batch"] = []field{{"items", "List[" + name + "]"}}
		if name == "Int" {
			// A real scalar still wins even when an archive provides a matching record.
			checkDocumentJSON(t, m, `{"items":[1,2]}`)
			checkDocumentJSON(t, m, `{"items":[{"value":1}]}`)
			continue
		}
		input := `{"items":[]}`
		if _, ok := m.scanTypedJSONDocument(input, "Batch"); ok {
			t.Errorf("unexpected plan for %s", name)
		}
		checkDocumentJSON(t, m, input)
	}
}

func TestTypedNestedCollections(t *testing.T) {
	m := documentTestMachine()
	for _, tc := range []struct {
		typ, input string
		fast       bool
	}{
		{"Dict[Text,Int]", `{"a":1,"b":2,"c":3,"d":4,"å":9223372036854775808}`, true},
		{"Dict[Text,Dict[Text,Text]]", `{"scope":{"色":"🐝"},"b":{}}`, true},
		{"Dict[Text,List[Int]]", `{"a":[1,2],"b":[]}`, true},
		{"Dict[Text,Int]", `{"a":true,"\u0061":1}`, false},
		{"Dict[Text,Int]", `{"a":0,"b":true}`, false},
		{"Dict[Text,Int]", `{"a":2,}`, false},
		{"Dict[Int,Int]", `{"1":1}`, false},
		{"List[List[Text]]", `[[],["avc1.42E01E","mp4a.40.2"],["a\nb","\ud83d\udc1d"]]`, true},
		{"List[Dict[Text,Int]]", `[{"start":0,"end":10},{},{"end":9223372036854775808}]`, true},
		{"List[Dict[Text,List[Text]]]", `[{"å":["日本語"],"b":[],"c":[],"d":[],"e":[]}]`, true},
		{"List[Dict[Text,Int]]", `[{"a":1,"\u0061":2}]`, false},
		{"List[Dict[Text,Int]]", `[{"a":1},{"a":true}]`, false},
		{"List[Dict[Text,Int]]", `[{"a":1},]`, false},
		{"List[Dict[Int,Int]]", `[{"1":2}]`, false},
		{"List[List[Int]]", `[[1,-2,9223372036854775808],[0]]`, true},
		{"List[List[Bool]]", `[[true,false],[],[true]]`, true},
		{"List[List[List[Int]]]", `[[[1],[]],[[0]]]`, true},
		{"List[List[Dict[Text,Int]]]", `[[{"a":1,"b":2},{"a":3}]]`, true},
		{"List[List[Meta]]", `[[{"flags":[[false]],"value":"ok"}]]`, true},
		{"List[List[List[List[Int]]]]", `[[[[1,2],[3]],[[4,5],[6],[7]]],[[[8,9],[10]],[[11],[12,13]]]]`, true},
		{"List[Dict[Text,List[Int]]]", `[{"a":[1,2]},{"b":[3],"c":[4,5],"\u0062":[6]}]`, false},
		{"List[Dict[Text,List[Int]]]", `[{"a":[1,2]},{"b":[3],"b":[false]}]`, false},
		{"List[List[Text]]", `[["x"],[false]]`, false},
		{"List[List[Text]]", `[["x"],["y",]]`, false},
		{"List[List[Text]]", `[["x"]]true`, false},
		{"List[List[Meta]]", `[[{"value":0,"value":"ok","flags":[]}]]`, false},
		{"List[List[Dict[Text,Int]]]", `[[{"a":false,"\u0061":1}]]`, false},
		{"List[List[Dict[Int,Int]]]", `[[{"0":1}]]`, false},
		{"List[List[Float]]", `[[1,2.5]]`, false},
		{strings.Repeat("List[", 16) + "Text" + strings.Repeat("]", 16), `[]`, false},
	} {
		if _, ok := m.scanTypedJSONDocument(tc.input, tc.typ); ok != tc.fast {
			t.Errorf("unexpected typed path for %s %s", tc.typ, tc.input)
		}
		got, err := jsonObservation(func() any { return m.decodeTypedJSON(tc.input, tc.typ) })
		want, expected := jsonObservation(func() any { return m.guardOwnedJSON(parseJSON(tc.input), tc.typ) })
		if got != want || err != expected {
			t.Errorf("%s %s: got %q / %q, want %q / %q", tc.typ, tc.input, got, err, want, expected)
		}
	}
}

func FuzzDocumentJSON(f *testing.F) {
	for _, row := range []string{documentRow, `{}`, `{"n":true}`, documentRow + "," + documentRow} {
		f.Add(row)
	}
	m := documentTestMachine()
	f.Fuzz(func(t *testing.T, row string) {
		checkDocumentJSON(t, m, `{"items":[`+row+`],"title":"ok"}`)
	})
}

func TestEmptyDocumentLists(t *testing.T) {
	m := documentTestMachine()
	input := "[" + strings.Repeat("[],", 1023) + "[]]"
	var rows []any
	allocs := testing.AllocsPerRun(10, func() {
		rows = m.decodeTypedJSON(input, "List[List[Int]]").([]any)
	})
	if len(rows) != 1024 || allocs >= 1024 {
		t.Fatalf("%d empty rows took %.0f allocations", len(rows), allocs)
	}
	for _, row := range rows {
		if xs := row.([]any); xs == nil || cap(xs) != 0 {
			t.Fatal("empty rows must be non-nil and grow independently")
		}
	}
}

func TestRepeatedDocumentLists(t *testing.T) {
	m := documentTestMachine()
	input := "[" + strings.Repeat("[2,4,8],", 1023) + "[2,4,8]]"
	var rows []any
	allocs := testing.AllocsPerRun(10, func() {
		rows = m.decodeTypedJSON(input, "List[List[Int]]").([]any)
	})
	if len(rows) != 1024 || allocs >= 1536 {
		t.Fatalf("%d rows took %.0f allocations", len(rows), allocs)
	}
	for _, row := range rows[1:] {
		xs := row.([]any)
		if cap(xs) != len(xs) || render(xs, "compact") != "[2,4,8]" {
			t.Fatal("neighboring slots exposed or overwritten")
		}
		xs[0] = nil
	}
	if rows[0].([]any)[0] == nil {
		t.Fatal("two rows shared a writable slot")
	}
	for _, n := range []int{1, 31, 32, 33, 64} {
		input := `[[[1],[` + strings.Repeat("2,", n-1) + `3]],[[4,5],[],[6]]]`
		v, ok := m.scanTypedJSONDocument(input, "List[List[List[Int]]]")
		if !ok || render(v, "compact") != input {
			t.Fatalf("nested lists changed at length %d", n)
		}
	}
}

func TestDocumentOuterListReserve(t *testing.T) {
	m := documentTestMachine()
	const typ = "List[List[Int]]"
	prefix := "[" + strings.Repeat("[2,4,8],", 1023)
	input := prefix + "[2,4,8]]"
	v, ok := m.scanTypedJSONDocument(input, typ)
	if !ok || cap(v.([]any)) != 1024 || render(v, "compact") != input {
		t.Fatal("uniform rows must fit in one final allocation")
	}
	for _, tail := range []string{"[false]]", "]", "[]]true"} {
		if _, ok = m.scanTypedJSONDocument(prefix+tail, typ); ok {
			t.Fatalf("accepted malformed suffix %q", tail)
		}
	}
	// A wide last item must not inflate the outer table without bound.
	input = prefix + "[" + strings.Repeat("0,", 1<<15) + "1]]"
	v, ok = m.scanTypedJSONDocument(input, typ)
	if !ok || cap(v.([]any)) > 4096 || render(v, "compact") != input {
		t.Fatal("wide row changed the outer table")
	}
}

func TestDocumentScalarListReserve(t *testing.T) {
	m := documentTestMachine()
	for _, tc := range []struct {
		kind, token string
		n           int
	}{
		{"Int", "-14", 1000}, {"Bool", "true", 1024},
	} {
		typ := "List[List[" + tc.kind + "]]"
		prefix := "[[" + strings.Repeat(tc.token+",", tc.n-1)
		input := prefix + tc.token + "]," + strings.Repeat("[],", 2000) + "[]]"
		v, ok := m.scanTypedJSONDocument(input, typ)
		if !ok || cap(v.([]any)[0].([]any)) != tc.n || render(v, "compact") != input {
			t.Errorf("%s list reserve crossed its closing bracket", tc.kind)
		}
		if _, ok = m.scanTypedJSONDocument(prefix+"null]]", typ); ok {
			t.Fatal("accepted invalid item after reserving")
		}
	}
}

func BenchmarkNestedLists(b *testing.B) {
	m := documentTestMachine()
	offers := make([]string, 128)
	for i := range offers {
		offers[i] = fmt.Sprintf(`["avc1.42%02x1E","mp4a.40.2"]`, i)
	}
	for _, tc := range []struct{ name, typ, input string }{
		{"codec1", "List[List[Text]]", "[" + offers[0] + "]"},
		{"codecs128", "List[List[Text]]", "[" + strings.Join(offers, ",") + "]"},
		{"empty1024", "List[List[Int]]", "[" + strings.Repeat("[],", 1023) + "[]]"},
		{"mixed1024", "List[List[Int]]", "[" + strings.Repeat("[],[2,4,8],", 511) + "[],[2,4,8]]"},
		{"table1024", "List[List[Int]]", "[" + strings.Repeat("[2,4,8],", 1023) + "[2,4,8]]"},
		{"pairs4096", "List[List[Text]]", "[" + strings.Repeat(`["🐝","Åäö"],`, 4095) + `["🐝","Åäö"]]`},
	} {
		b.Run(tc.name, func(b *testing.B) {
			b.ReportAllocs()
			for i := 0; i < b.N; i++ {
				m.decodeTypedJSON(tc.input, tc.typ)
			}
		})
	}
}

func BenchmarkNestedDocument(b *testing.B) {
	m := documentTestMachine()
	input := `{"items":[` + strings.Repeat(documentRow+",", 999) + documentRow + `],"title":"🐝"}`
	b.Run("canonical", func(b *testing.B) {
		b.ReportAllocs()
		for i := 0; i < b.N; i++ {
			m.guardOwnedJSON(parseJSON(input), "Batch")
		}
	})
	b.Run("typed", func(b *testing.B) {
		b.ReportAllocs()
		for i := 0; i < b.N; i++ {
			m.decodeTypedJSON(input, "Batch")
		}
	})
}

func TestDocumentRepeatedIntegersAreLocalImmutableValues(t *testing.T) {
	m := documentTestMachine()
	m.records["Codes"] = []field{{"xs", "List[Int]"}}
	const input = `{"xs":[127,0,127,-1,128,0,9223372036854775808]}`
	read := func() []any {
		doc, ok := m.scanTypedJSONDocument(input, "Codes")
		if !ok {
			t.Fatal("expected document plan")
		}
		return doc.(*object).value(0).([]any)
	}
	first, second := read(), read()
	if first[0] != first[2] || first[1] != first[5] || first[0] == second[0] {
		t.Fatal("integer sharing must be local to this document")
	}
	var p documentCursor
	p.copyList(first, "Int")
	p.copyList([]any{"unrelated"}, "Text")
	if p.intCells != nil {
		t.Fatal("shared list block retained an unbounded value")
	}
	first[0] = integer(0)
	if render(first[2], "compact") != "127" || render(total(second), "compact") != "9223372036854776189" ||
		render(second, "compact") != "[127,0,127,-1,128,0,9223372036854775808]" {
		t.Fatal("list replacement or reduction changed a shared integer")
	}
}

func TestDocumentDictionaries(t *testing.T) {
	m := documentTestMachine()
	m.records["Batch"] = []field{{"items", "List[Dict[Text, Dict[Text,Int]]]"}, {"labels", "Dict[Text, Text]"}}
	for _, test := range []struct {
		input    string
		eligible bool
	}{
		{`{"items":[],"labels":{}}`, true},
		{`{"labels":{"z":"行","a":"✓","":"x"},"items":[{"å":{"b":1,"a":99999999999999999999}},{}]}`, true},
		{`{"items":[{"a":{},"\u0061":{}}],"labels":{}}`, false},
		{`{"items":[{"a":{"x":"bad","x":2}}],"labels":{}}`, false},
		{`{"items":[],"labels":{"\u0062":"hi","b":"bye"}}`, false},
		{`{"items":[],"labels":{"a":1}}`, false},
		{`{"items":[],"labels":{"a":"x",}}`, false},
		{`{"items":[],"labels":{"a" "x"}}`, false},
		{`{"items":[],"labels":{"a":"x" "b":"y"}}`, false},
		{`{"items":[],"labels":{"a":null}}!`, false},
	} {
		if _, ok := m.scanTypedJSONDocument(test.input, "Batch"); ok != test.eligible {
			t.Errorf("eligible = %v for %q", ok, test.input)
		}
		checkDocumentJSON(t, m, test.input)
	}
	for _, desc := range []string{"Dict[Int,Text]", "Dict[Text]", "Dict[Text,Text,Int]", "Dict[Text,Batch]", "Dict[Text,Any]", "Dict[Text,Int"} {
		m.records["Batch"] = []field{{"d", desc}}
		if _, ok := m.scanTypedJSONDocument(`{"d":{}}`, "Batch"); ok {
			t.Errorf("unexpected plan for %s", desc)
		}
	}
}

func TestDocumentDictionaryKeysDoNotRetainInput(t *testing.T) {
	m := documentTestMachine()
	m.records["Batch"] = []field{{"d", "List[Dict[Text,Int]]"}}
	input := strings.Join([]string{`{"d":[{"manifest/build-output.json":1},{"manifest/build-output.json":2`, `}]}`}, "")
	doc, ok := m.scanTypedJSONDocument(input, "Batch")
	if !ok {
		t.Fatal("expected typed document")
	}
	dicts := doc.(*object).value(0).([]any)
	key := dicts[0].(*object).keys[0]
	inputStart := uintptr(unsafe.Pointer(unsafe.StringData(input)))
	keyStart := uintptr(unsafe.Pointer(unsafe.StringData(key)))
	if keyStart >= inputStart && keyStart < inputStart+uintptr(len(input)) {
		t.Fatal("dictionary key retains the JSON input")
	}
	if unsafe.StringData(key) != unsafe.StringData(dicts[1].(*object).keys[0]) {
		t.Fatal("repeated dictionary key was copied twice")
	}
}

func FuzzDocumentDictionaries(f *testing.F) {
	for _, dict := range []string{`{}`, `{"a":[true,false]}`, `{"x":[],"x":[false]}`, `{"x":0}`} {
		f.Add(dict)
	}
	f.Fuzz(func(t *testing.T, dict string) {
		m := documentTestMachine()
		m.records["Batch"] = []field{{"d", "Dict[Text,List[Bool]]"}}
		checkDocumentJSON(t, m, `{"d":`+dict+`}`)
	})
}

func TestDocumentDictionaryGrowth(t *testing.T) {
	m := documentTestMachine()
	m.records["Batch"] = []field{{"d", "Dict[Text,Bool]"}}
	for n := 0; n <= 8; n++ {
		fields := []string{}
		for _, key := range "zyxwvuts"[:n] {
			fields = append(fields, "\""+string(key)+"\":true")
		}
		input := `{"d":{` + strings.Join(fields, ",") + `}}`
		checkDocumentJSON(t, m, input)
		v, ok := m.scanTypedJSONDocument(input, "Batch")
		if !ok {
			t.Fatalf("did not read %s", input)
		}
		d := v.(*object).value(0).(*object)
		if (d.slots() != nil) != (n <= 4) {
			t.Fatalf("wrong representation for %d keys", n)
		}
		clone := d.copy()
		d.set("extra", false)
		if _, ok := clone.lookup("extra"); ok || len(clone.keys) != n {
			t.Fatal("copy changed after extension")
		}
		if n > 0 {
			d.set("z", false)
			if clone.value(0) != true || d.value(0) != false || len(d.keys) != n+1 {
				t.Fatal("aliased or reordered")
			}
			duplicate := `{"d":{` + strings.Join(fields, ",") + `,"\u007a":false}}`
			if _, ok := m.scanTypedJSONDocument(duplicate, "Batch"); ok {
				t.Fatal("missed duplicate")
			}
			checkDocumentJSON(t, m, duplicate)
		}
	}
}

func TestDocumentReusesRecentSignedIntegersWithoutAliasingSlots(t *testing.T) {
	m := documentTestMachine()
	const input = "[[128,129,128,-1,-1,136,128],[-9223372036854775808,-9223372036854775808,9223372036854775807,9223372036854775808]]"
	read := func() []any {
		doc, ok := m.scanTypedJSONDocument(input, "List[List[Int]]")
		if !ok || render(doc, "compact") != input {
			t.Fatal("an integer changed after a collision or overflow")
		}
		return doc.([]any)
	}
	first, second := read(), read()
	row, limits := first[0].([]any), first[1].([]any)
	if row[0] != row[2] || row[3] != row[4] || limits[0] != limits[1] || row[0] == second[0].([]any)[0] {
		t.Fatal("expected exact matches within one document only")
	}
	row[0] = nil
	if render(row[2], "compact") != "128" || render(second, "compact") != input {
		t.Fatal("changing one slot changed another")
	}
}
