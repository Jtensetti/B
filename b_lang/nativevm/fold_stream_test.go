package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"testing"
	"testing/iotest"
)

func TestFoldStreamMatchesMaterialization(t *testing.T) {
	const source = `record Entry { label: Text, n: Int, ok: Bool }
print next_line()
let data: List[Entry] = read_json(read_input())
assert tally(data) <= 3
let stats = summarize item in data {
  size: count
  accepted: count where item.ok
  hot: sum item.n where item.label == "hot"
  negative: count where item.n < 0
  large: count where not item.ok and item.n > 9223372036854775807
  total: sum item.n
}
print write_typed_json(stats)
print next_line()
`
	const row = `{"label":"hot","n":1,"ok":true}`
	const wide = `{"n":170141183460469231731687303715884105731,"ok":false,"label":"hot"}`
	const escaped = `{ "ok" : false , "\u006e" : -2, "label" : "h\u006ft" }`
	const capped = "[" + row + "," + row + "," + row + ","
	space := strings.Repeat(" \t\r\n ", 1<<16) // Still 256 KiB after Preview normalizes CRLF.
	late := "[" + row + "," + space
	long := strings.Replace(row, "hot", strings.Repeat("a", 256<<10)+"🐝", 1)

	for _, edition := range []string{"0.38", "0.39-preview"} {
		compile := func(code string) *program {
			p, _ := compileSource("stream.bee", code, edition, nil)
			raw, err := json.Marshal(p)
			if err != nil {
				t.Fatal(err)
			}
			return loadProgram(raw)
		}
		// A second reference to data forces the ordinary decoder and reducer.
		stream := compile(source)
		retain := compile(source + "let after = tally(data)\n")
		unbounded := strings.Replace(source, "assert tally(data) <= 3\n", "", 1)
		streamAll := compile(unbounded)
		retainAll := compile(unbounded + "let after = tally(data)\n")
		unicodeError := ""
		if edition == "0.39-preview" {
			unicodeError = "E_VALUE"
		}
		for _, tc := range []struct {
			name, input, diagnostic string
			noCap                   bool
		}{
			{"empty", " \r\n[\t ]\r", "", false},
			{"wrong_root", row, "E_TYPE", false},
			{"unfinished", "[" + row, "E_VALUE", false},
			{"leading_space", strings.Repeat(" ", 256<<10) + "[" + row + "]", "", false},
			{"fraction_separator", "[" + row + ".1]", "E_VALUE", false},
			{"exponent_separator", "[" + row + "e1]", "E_VALUE", false},
			{"escaped", "[" + row + ",\r\n" + escaped + "," + wide + "]", "", false},
			{"pair", "[" + strings.Replace(row, "hot", `\uD83D\uDC1D`, 1) + "]", "", false},
			{"split_utf8", "[" + strings.Replace(row, "hot", "🐝", 1) + "]", "", false},
			{"overflow", `[{"label":"hot","n":9223372036854775807,"ok":false},` + row + "]", "", false},
			{"underflow", `[{"n":-9223372036854775808,"ok":true,"label":"hot"},` + escaped + "]", "", false},
			{"surrogate", "[" + strings.Replace(row, "hot", `\uD800`, 1) + "]", unicodeError, false},
			{"bad_utf8", "[" + strings.Replace(row, "hot", "\xff", 1) + "]", unicodeError, false},
			{"cap", capped + wide + "]", "E_ASSERT", false},
			{"type_after_cap", capped + row + `,{"n":7,"ok":1,"label":"hot"}]`, "E_TYPE", false},
			{"duplicate_key", `[{"n":false,"n":1,"ok":true,"label":"hot","more":[{}]}]`, "", false},
			{"duplicate_bool", `[{"n":1,"ok":true,"label":"hot",` + space + `"\u006fk":false}]`, "", false},
			{"duplicate_bad_bool", `[{"n":1,"label":"hot","ok":true,"ok":0}]`, "E_TYPE", false},
			{"late_type", late + "false]", "E_TYPE", false},
			{"late_fraction", late + strings.Replace(row, ":1,", ":1.0,", 1) + "]", "E_TYPE", false},
			{"late_syntax_after_type", "[" + row + ",false," + space + "]", "E_VALUE", false},
			{"late_trailing_data", late + row + "] 0", "E_VALUE", false},
			{"late_surrogate_after_syntax", "[?]" + late + `"\uDC00"]`, "E_VALUE", false},
			{"late_utf8_after_surrogate", `["\uD800"]` + late + "\xff", "E_VALUE", false},
			{"io_after_invalid_input", "[?]" + late + "\xff", "E_IO", false},
			{"io_with_final_byte", "[" + row + "]", "E_IO", false},
			{"io_with_invalid_byte", "[?]\xff", "E_IO", false},
			{"long_record", "[" + long + "," + row + "]", "", true},
			{"many_records", "[" + strings.Repeat(row+",", 9000) + escaped + "," + wide + "]", "", true},
		} {
			t.Run(edition+"/"+tc.name, func(t *testing.T) {
				a, b := stream, retain
				if tc.noCap {
					a, b = streamAll, retainAll
				}
				want, refErr, retained := observeFoldStream(b, tc.input, tc.diagnostic == "E_IO")
				got, err, kept := observeFoldStream(a, tc.input, tc.diagnostic == "E_IO")
				if got != want || err != refErr {
					t.Fatalf("stream (%q, %q), materialized (%q, %q)", got, err, want, refErr)
				}
				if code, _, _ := strings.Cut(err, ":"); code != tc.diagnostic {
					t.Fatalf("expected %q, got %q", tc.diagnostic, err)
				}
				if err == "" && (kept || !retained) {
					t.Fatalf("input retained by stream=%t, control=%t", kept, retained)
				}
			})
		}
	}
}

func observeFoldStream(p *program, data string, interrupt bool) (string, string, bool) {
	const header = "header\r\n"
	var input io.Reader = strings.NewReader(header + data)
	switch {
	case interrupt && len(data) < 1024:
		// Deliver the final bytes and a one-shot error in the same Read.
		r := iotest.DataErrReader(iotest.TimeoutReader(strings.NewReader(data)))
		input = io.MultiReader(strings.NewReader(header), r)
	case interrupt:
		input = iotest.DataErrReader(io.MultiReader(input, iotest.ErrReader(errors.New("stream interrupted"))))
	case len(data) < 4096:
		input = iotest.OneByteReader(input)
	}
	var output strings.Builder
	var kept bool
	_, diagnostic := jsonObservation(func() any {
		m := instantiate(p, bufio.NewReader(input), &output)
		_, kept = m.global.lookup("data")
		return true
	})
	return output.String(), diagnostic, kept
}

// Older archives can carry a record declaration sharing a name with
// a built-in type. Its name must not override ordinary type resolution.
func TestFoldStreamBuiltinCollision(t *testing.T) {
	const source = `record StoredEntry { n: Int }
let header = next_line()
let data: List[StoredEntry] = read_json(read_input())
let stats = summarize item in data {
    size: count
}
print write_typed_json(stats)
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		p, _ := compileSource("archive.bee", source, edition, nil)
		raw, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		image := loadProgram([]byte(strings.ReplaceAll(string(raw), "StoredEntry", "Int")))
		_, diag, _ := observeFoldStream(image, `[{"n":1}]`, false)
		if !strings.HasPrefix(diag, "E_TYPE: expected Int") {
			t.Errorf("%s unexpected diagnostic %q", edition, diag)
		}
		out, diag, kept := observeFoldStream(image, `[1]`, false)
		if strings.TrimSpace(out) != `{"size": 1}` || diag != "" || !kept {
			t.Errorf("%s unexpected output %q diagnostic %q kept %v", edition, out, diag, kept)
		}
	}
}

func TestFoldStreamColumnComparison(t *testing.T) {
	const source = `record Ticket { x: Int, y: Int }
let header = next_line()
let data: List[Ticket] = read_json(read_input())
let stats = summarize t in data {
    exact: count where t.x == -t.y
    lower: count where t.x < t.y
    greater: count where t.y > -t.x
    net: sum t.y
}
print write_typed_json(stats)
`
	const rows = `[{"x":4,"y":-4},{"x":0,"y":0},{"x":-8,"y":2},
	{"x":9223372036854775808,"y":-9223372036854775808},
	{"x":-9223372036854775808,"y":-9223372036854775808},
	{"x":-340282366920938463463374607431768211456,"y":340282366920938463463374607431768211456},
	{"x":3,"y":340282366920938463463374607431768211456}]`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		run := func(code string) (string, string, bool) {
			p, _ := compileSource("ticket.bee", code, edition, nil)
			raw, err := json.Marshal(p)
			if err != nil {
				t.Fatal(err)
			}
			return observeFoldStream(loadProgram(raw), rows, false)
		}
		want, refErr, retained := run(source + "let after = tally(data)\n")
		got, diag, kept := run(source)
		if got != want || refErr != "" || diag != "" || kept || !retained {
			t.Errorf("%s streamed (%q, %q, %t), retained (%q, %q, %t)", edition, got, diag, kept, want, refErr, retained)
		}
	}
}

// Keep an accepted first record to exercise the transition to the
// ordinary decoder at an arbitrary byte in the remaining input.
func FuzzFoldStreamTail(f *testing.F) {
	const code = `record Ticket { x: Int, note: Text }
let header = next_line()
let data: List[Ticket] = read_json(read_input())
let stats = summarize t in data {
    total: sum t.x where t.note == "paid"
}
print write_typed_json(stats)
`
	build := func(code string) *program {
		p, _ := compileSource("ticket.bee", code, "0.39-preview", nil)
		raw, err := json.Marshal(p)
		if err != nil {
			f.Fatal(err)
		}
		return loadProgram(raw)
	}
	stream, retained := build(code), build(code+"let after = tally(data)\n")
	for _, tail := range []string{`]`, `,{"x":1,"note":"paid"}]`, `,false,]`, `,{"note":"\uD800"}]`, ` 7`, "]\xff"} {
		f.Add(tail)
	}
	f.Fuzz(func(t *testing.T, tail string) {
		input := `[{"x":7,"note":"paid"}` + tail
		got, diag, _ := observeFoldStream(stream, input, false)
		want, refErr, _ := observeFoldStream(retained, input, false)
		if got != want || diag != refErr {
			t.Fatalf("stream (%q, %q), materialized (%q, %q)", got, diag, want, refErr)
		}
	})
}
