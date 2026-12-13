package main

import (
	"bytes"
	"fmt"
	"math"
	"math/big"
	"strings"
	"testing"
)

func TestFoldScanSchema(t *testing.T) {
	for _, fields := range [][]field{
		nil, {{"id", "Int"}, {"id", "Bool"}}, {{"id", "Float"}},
		{{"name", "Option[Text]"}}, {{"id", "Int[unit]"}}, {{"lines", "List[Int]"}},
		{{"a\"b", "Int"}}, {{"a\\b", "Int"}}, {{"a\tb", "Int"}}, {{"\xff", "Text"}},
	} {
		if newFoldScanner(fields) != nil {
			t.Fatalf("unexpected fast schema %q", fields)
		}
	}
	var fields []field
	var members []string
	for i := 0; i < 32; i++ {
		fields = append(fields, field{fmt.Sprintf("v%d", i), "Int"})
		members = append(members, fmt.Sprintf(`"v%d":%d`, 31-i, 31-i))
	}
	p := newFoldScanner(fields)
	if p == nil || newFoldScanner(append(fields, field{"extra", "Int"})) != nil {
		t.Fatal("expected up to 32 columns")
	}
	var row foldRow
	b := []byte("{" + strings.Join(members, ",") + "}")
	if n := p.scan(b, &row); n != len(b) {
		t.Fatalf("32 columns consumed %d bytes", n)
	}
	for i, cell := range row {
		if cell.n != int64(i) {
			t.Fatalf("column %d got %d", i, cell.n)
		}
	}
	members[31] = members[0]
	if p.scan([]byte("{"+strings.Join(members, ",")+"}"), &row) != 0 {
		t.Fatal("duplicate column 31")
	}
}

func TestFoldScanRecord(t *testing.T) {
	p := newFoldScanner([]field{{"id", "Int"}, {"id_long", "Text"}, {"ok", "Bool"}})
	var row foldRow
	for _, tc := range []struct {
		input string
		id    int64
		text  string
		ok    bool
	}{
		{`{"id":-5,"id_long":"a,}:[{]","ok":true}`, -5, "a,}:[{]", true},
		{`{"ok":false,"id_long":"","id":-0}`, 0, "", false},
		{`{"ok":true,"id_long":"Åtgärd 🐝","id":9223372036854775807}`, math.MaxInt64, "Åtgärd 🐝", true},
		{"{\n\t\"id_long\" : \"x\", \r\"id\": -9223372036854775808 , \"ok\" : false\n}", math.MinInt64, "x", false},
	} {
		b := []byte(tc.input + " \n,{}]")
		for i := 0; i < len(tc.input); i++ {
			if p.scan(b[:i], &row) != 0 {
				t.Fatalf("accepted partial object %q", b[:i])
			}
		}
		row[0].wide = big.NewInt(42)
		if got := p.scan(b, &row); got != len(tc.input) {
			t.Fatalf("%q consumed %d bytes", tc.input, got)
		}
		if row[0].wide != nil || row[0].n != tc.id || string(row[1].text) != tc.text || row[2].flag != tc.ok {
			t.Fatalf("%q got %+v", tc.input, row[:3])
		}
		if len(tc.text) > 0 {
			at := bytes.Index(b, []byte(`"`+tc.text+`"`)) + 1
			if &row[1].text[0] != &b[at] || cap(row[1].text) != len(tc.text) {
				t.Fatal("expected bounded borrowed text")
			}
		}
		// The next refill can overwrite all bytes, including cached keys.
		clear(b)
	}
}

func TestFoldScanFallback(t *testing.T) {
	p := newFoldScanner([]field{{"n", "Int"}, {"s", "Text"}, {"b", "Bool"}})
	var row foldRow
	for _, bad := range []string{
		"", "[]", "{}", `"n":0,"s":"","b":true}`,
		`{"n":1,"s":"x"}`, `{"n":1,"n":2,"b":true}`, `{"b":true,"n":1,"b":false}`,
		`{"n":1,"s":"x","extra":false}`, `{"n":1,"s":"","b":true,"n":2}`,
		`{"n":1,"s":"x","b":true,}`, `{"n":1 "s":"x","b":true}`, `{"n":1,"s" "x","b":true}`,
		`{"n":1,"s":0,"b":true}`, `{"n":1,"s":"x","b":null}`, `{"n":1,"s":"x","b":false0}`,
		`{"n":1,"s":"x","b":"true"}`, `{"n":1,"s":"x","b":True}`,
		`{"\u006e":1,"s":"x","b":true}`, `{"n":1,"s":"\u2122","b":true}`,
		`{"n":1,"s":"x\"y","b":true}`, `{"n":1,"s":"a\\b","b":true}`,
		"{\"n\":1,\"s\":\"\xff\",\"b\":true}", "{\"n\":1,\"s\":\"x\ny\",\"b\":true}",
		"{\"n\":\v1,\"s\":\"\",\"b\":true}", "{\"n\":1,\"s\":\"\",\"b\":false\f}",
	} {
		if p.scan([]byte(bad), &row) != 0 {
			t.Fatalf("expected fallback for %q", bad)
		}
		good := []byte(`{"b":true,"s":"recovered","n":7}`)
		if p.scan(good, &row) != len(good) || row[0].n != 7 || string(row[1].text) != "recovered" || !row[2].flag {
			t.Fatalf("cache corrupted after %q", bad)
		}
	}
}

func TestFoldScanInvalidIntegers(t *testing.T) {
	p := newFoldScanner([]field{{"n", "Int"}})
	var row foldRow
	for _, value := range []string{"", "-", "+1", "00", "-01", "1.0", "1e2", "1_2", "true", "null", `"1"`,
		"9223372036854775808", "-9223372036854775809", "10000000000000000000", strings.Repeat("9", 256)} {
		if p.scan([]byte(`{"n":`+value+`}`), &row) != 0 {
			t.Fatalf("accepted %q", value)
		}
	}
}

func TestFoldScanPermutationAllocations(t *testing.T) {
	p := newFoldScanner([]field{{"label", "Text"}, {"value", "Int"}})
	var row foldRow
	a := []byte(`{"label":"small","value":-4}`)
	b := []byte(`{"value":73,"label":"large"}`)
	if allocs := testing.AllocsPerRun(100, func() {
		if p.scan(a, &row) != len(a) || p.scan(b, &row) != len(b) {
			t.Fatal("reordered record fell back")
		}
	}); allocs != 0 {
		t.Fatalf("allocated %v times per alternating pair", allocs)
	}
}
