package main

import (
	"reflect"
	"strings"
	"testing"
)

const bareProgram = `{"schema":"bir","version":2,"execution_rules":1,"language_edition":"0.38","statements":[`
const barePrint = `{"op":"print","expression":{"op":"literal","type":"Int","value":9007199254740993}}`

func TestStandaloneDecodingMatchesGeneralReader(t *testing.T) {
	for _, body := range []string{
		`]`,
		barePrint + `]`,
		`{"api_types":["Int","Int"],"op":"fn","name":"id","type":"Int","parameters":[{"name":"x","type":"Int"}],"expression":{"op":"name","value":"x"},"requires":{"op":"literal","value":true},"ensures":{"op":"literal","value":false}}]`,
		`{"op":"let","name":"r","type":"R","expression":{"op":"record_make","value":{"record":"R","fields":["x"]},"operands":[{"op":"literal","value":"Å\\\"\u00fc"}]}}],"records":[{"name":"R","fields":[{"name":"x","type":"Text"}]}]`,
		`{"op":"assert","target":"test","expression":{"op":"list","operands":[{"op":"literal","value":-0.10e4},{"op":"literal","value":null},{"op":"literal","value":[1,"two"]}]}}],"enums":[]`,
	} {
		raw := []byte(bareProgram + body + "}\n")
		if decodeStandalone(raw) == nil {
			t.Fatalf("unexpected fallback for %s", raw)
		}
		if !reflect.DeepEqual(loadEmbeddedProgram(raw), loadProgram(raw)) {
			t.Fatalf("different decoded programs for %s", raw)
		}
	}
}

func TestStandaloneOperandsSurviveBlockAndStatementGrowth(t *testing.T) {
	const literal = `{"op":"literal","type":"Int","value":42}`
	const list = `{"op":"print","expression":{"op":"list","operands":[`
	raw := []byte(bareProgram + list + strings.Repeat(literal+",", 200) + literal +
		`]}}` + strings.Repeat(","+barePrint, 100) + "]}")
	p := decodeStandalone(raw)
	if p == nil || !reflect.DeepEqual(p, loadProgram(raw)) {
		t.Fatal("standalone reader lost an expression during growth")
	}
	nodes := p.Statements[0].Expression.Operands
	nodes[0].Value = nil
	for _, e := range nodes[1:] {
		if e.Value == nil {
			t.Fatal("operands share a mutable expression")
		}
	}
}

func TestStandaloneFallbackAndValidation(t *testing.T) {
	read := func(load func([]byte) *program, raw []byte) (p *program, problem any) {
		defer func() { problem = recover() }()
		p = load(raw)
		return
	}
	valid := bareProgram + barePrint + "]}"
	for _, raw := range []string{
		strings.Replace(valid, `"version":2`, `"version":1`, 1),
		strings.Replace(valid, `"value":`, `"value":123,"value":`, 1),
		strings.Replace(valid, `"type":`, `"foreign":"host","type":`, 1),
		strings.Replace(valid, `"print"`, `"unknown"`, 1),
		strings.Replace(valid, `"literal"`, `"neg"`, 1),
		strings.Replace(valid, `"Int"`, `"\q"`, 1),
		strings.Replace(valid, `"statements":`, `"links":{"a":"b"},"statements":`, 1),
		valid[:len(valid)-1], valid + "{}",
		bareProgram + `{"op":"print","expression":{"op":"literal","value":` +
			strings.Repeat("[", 9997) + "0" + strings.Repeat("]", 9997) + "}}]}",
	} {
		want, wantErr := read(loadProgram, []byte(raw))
		got, gotErr := read(loadEmbeddedProgram, []byte(raw))
		if !reflect.DeepEqual(got, want) || !reflect.DeepEqual(gotErr, wantErr) {
			t.Fatalf("different program or diagnostic for %.150s: %v vs %v", raw, gotErr, wantErr)
		}
	}
}

func BenchmarkStandaloneExpressions(b *testing.B) {
	raw := []byte(bareProgram + strings.Repeat(barePrint+",", 999) + barePrint + "]}")
	for name, load := range map[string]func([]byte) *program{"general": loadProgram, "standalone": loadEmbeddedProgram} {
		b.Run(name, func(b *testing.B) {
			b.ReportAllocs()
			for i := 0; i < b.N; i++ {
				load(raw)
			}
		})
	}
}
