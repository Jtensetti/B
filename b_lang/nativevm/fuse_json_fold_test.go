package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

// Compiling a second reader of the source forces ordinary materialization.
// The outputs and diagnostics, including invalid data beyond the row cap,
// must be identical for both versions of the stored program.
func TestStreamedSelectionsMatchRetainedInput(t *testing.T) {
	const source = `record Sample { tag: Text, x: Int, y: Int, active: Bool, label: Text }
let data: List[Sample] = read_json(read_input())
assert tally(data) <= 3
let stats = summarize item in data {
  first: sum item.x where item.tag == "hot"
  others: count where item.tag != "hot"
  second: sum item.y where item.tag == "hot"
  selected: count where item.tag == "hot"
  n: count
  net: sum item.x
}
print write_typed_json(stats)
`
	const hot = `{"tag":"hot","x":170141183460469231731687303715884105731,"y":1,"active":true,"label":"A"}`
	const cold = `{"label":"B","y":2,"x":-7,"tag":"cold","active":false}`
	const third = `{"x":4,"y":-9007199254740993,"label":"C","tag":"hot","active":true}`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		compile := func(code string) *program {
			p, _ := compileSource("sample.bee", code, edition, nil)
			raw, err := json.Marshal(p)
			if err != nil {
				t.Fatal(err)
			}
			return loadProgram(raw)
		}
		streamed := compile(source)
		retained := compile(source + "let after = tally(data)\n")
		for _, input := range []string{"[]", "[" + hot + "," + cold + "," + third + "]",
			"[" + strings.Replace(hot, "hot", `\uD800`, 1) + "]",
			"[" + hot + "," + cold + "," + third + "," + hot + "]",
			"[" + hot + "," + cold + "," + third + ",{}]",
			"[" + cold + ",false]", "[" + cold + ",]", "[" + hot + "];"} {
			observe := func(p *program) (string, string, bool) {
				var out bytes.Buffer
				kept := false
				_, diag := jsonObservation(func() any {
					m := instantiate(p, bufio.NewReader(strings.NewReader(input)), &out)
					_, kept = m.global.lookup("data")
					return true
				})
				return out.String(), diag, kept
			}
			got, err, kept := observe(streamed)
			want, werr, _ := observe(retained)
			if got != want || err != werr {
				t.Fatalf("%s %q streamed (%q, %q) retained (%q, %q)", edition, input, got, err, want, werr)
			}
			if input == "["+hot+","+cold+","+third+"]" && (err != "" || kept || !strings.Contains(got, "170141183460469231731687303715884105735")) {
				t.Fatalf("%s kept %t output %q diagnostic %q", edition, kept, got, err)
			}
		}
	}
}
