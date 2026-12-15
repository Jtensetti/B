package main

import (
	"bufio"
	"encoding/json"
	"math"
	"math/big"
	"strings"
	"testing"
)

func TestComputedIntegersPreserveValueAndPrecision(t *testing.T) {
	var m, other machine
	small := m.computedInteger(3)
	if small != m.word("len", []any{"å🐝界"}) || small == other.computedInteger(3) {
		t.Fatal("wrong value sharing")
	}
	steps := m.word("range", []any{integer(4)}).([]any)
	if steps[3] != small || !equal(total(steps), integer(6)) || small.Int64() != 3 {
		t.Fatal("range or reduction changed a cached value")
	}
	left := make([]any, 1, 16)
	left[0] = small
	right := []any{integer(5)}
	out := m.binary("add", left, right).([]any)
	out[0], out[1] = false, true
	if left[0] != small || left[:2][1] != nil || !equal(right[0], integer(5)) {
		t.Fatal("list concatenation aliases input storage")
	}
	large := new(big.Int).Lsh(integer(1), 100)
	values := []any{integer(0), integer(-1), integer(255), integer(256), integer(math.MaxInt32), integer(-math.MaxInt32), big.NewInt(math.MinInt64), big.NewInt(math.MaxInt64), large, new(big.Int).Neg(large), 1.25, math.Copysign(0, -1)}
	for _, a := range values {
		for _, b := range values {
			for _, op := range []string{"add", "sub", "mul", "mod", "div"} {
				want, diag := jsonObservation(func() any { return arithmetic(op, a, b) })
				got, err := jsonObservation(func() any { return m.binary(op, a, b) })
				if got != want || err != diag {
					t.Fatalf("%v %s %v: got %q / %q, want %q / %q", a, op, b, got, err, want, diag)
				}
			}
		}
	}
}

func TestProjectedRecordOwnershipAndNestedGuards(t *testing.T) {
	m := machine{records: map[string][]field{
		"Page":     {{"items", "List[List[Text]]"}, {"n", "Float"}, {"title", "Option[Text]"}},
		"Repeated": {{"n", "Int"}, {"n", "Int"}},
	}}
	value := parseJSON(`{"n":1,"extra":false,"items":[["bee"],[]]}`)
	row := m.guard(value, "Page").(*object)
	other := m.guard(value, "Page").(*object)
	if row.slots() == nil || render(row, "compact") != `{"items":[["bee"],[]],"n":1.0,"title":null}` {
		t.Fatal(render(row, "compact"))
	}
	row.value(0).([]any)[0].([]any)[0] = "change"
	row.set("added", true)
	if render(other, "compact") != `{"items":[["bee"],[]],"n":1.0,"title":null}` || render(value, "compact") != `{"n":1,"extra":false,"items":[["bee"],[]]}` {
		t.Fatal("shared values or field names changed")
	}
	if got := m.guard(value, "Repeated").(*object); len(got.keys) != 1 || render(got, "compact") != `{"n":1}` {
		t.Fatal("duplicate field changed semantics")
	}
	nested := other.value(0).([]any)
	if borrowed := m.guardParameter(nested, "List[List[Text]]").([]any); &borrowed[0] != &nested[0] {
		t.Fatal("canonical nested parameter copied")
	}
	for _, typ := range []string{"List[List[Text]]", "List[List[Float]]", "List[List[Text],Int]", "List[List[Int]", "List[List[Text]]]", "List[Dict[Text, Int]]"} {
		for _, arg := range []any{nested, parseJSON(`[[1],[2.5]]`), parseJSON(`[["ok"],[false]]`), parseJSON(`[{"n":3}]`)} {
			want, diag := jsonObservation(func() any { return m.guard(arg, typ) })
			got, err := jsonObservation(func() any { return m.guardParameter(arg, typ) })
			if got != want || err != diag {
				t.Fatalf("%s %v: %q / %q, want %q / %q", typ, arg, got, err, want, diag)
			}
		}
	}
}

func TestSplitConsumersPreserveEmptyUnicodeAndIndex(t *testing.T) {
	var m machine
	for _, pair := range [][2]string{{"", ","}, {"aaabab", "ab"}, {"aaaaa", "aa"}, {"🐝x🐝🐝", "🐝"}, {"å\x00é", "\x00"}, {"x,y,", ","}} {
		text, sep := pair[0], pair[1]
		parts := strings.Split(text, sep)
		got := m.word("split", []any{text, sep}).([]any)
		if len(got) != len(parts) {
			t.Fatal(got)
		}
		for i, s := range parts {
			if got[i] != s || splitItem(text, sep, integer(i)) != s || splitItem(text, sep, integer(i-len(parts))) != s {
				t.Fatalf("%q %q at %d", text, sep, i)
			}
		}
		for _, n := range []*big.Int{integer(-1 - len(parts)), integer(len(parts)), big.NewInt(math.MaxInt64), big.NewInt(math.MinInt64), new(big.Int).Lsh(integer(1), 100)} {
			if splitItem(text, sep, n) != nil {
				t.Fatalf("out-of-bounds index %v", n)
			}
		}
	}
}

// The metered evaluator charges every expression. Compare results, retained
// input and faults with that path, including intentionally misleading Comb.
func TestRuntimeExpressionOrder(t *testing.T) {
	op := func(code string, v any, args ...*expr) *expr { return &expr{Op: code, Value: v, Operands: args} }
	lit := func(v any) *expr { return op("literal", v) }
	read := op("core", "read_line")
	name := op("name", "i")
	bad := op("name", "missing")
	split := op("builtin", "str_split", read, read)
	split.Type = "List[Text]"
	steps := op("core", "range", lit(json.Number("4")))
	add := func(x, y *expr) *expr { e := op("add", nil, x, y); e.Type = "Text"; return e }
	chain := read
	for i := 0; i < 11; i++ {
		chain = add(chain, read)
	}
	shadow := op("bind", "i", read, op("let_expr", "i", add(name, read), op("bind", "i", add(name, read), name)))
	for _, tc := range []struct {
		e     *expr
		input string
		work  int
	}{
		{op("index", nil, split, lit(json.Number("-2"))), "a--b--\n--\n", 5},
		{op("index", nil, split, bad), "abc\n\n", 4},
		{op("core", "len", split), "x🐝🐝\n🐝\n", 4},
		{op("list_comp", "i", split, add(name, read)), "a::b::\n::\n1\n2\n3\n", 13},
		{op("list_comp", "i", steps, read), "1\n2\n3\n4\n", 7},
		{op("list_comp", "i", steps, op("mul", nil, name, name), op("cmp", ">", name, lit(json.Number("1")))), "", 21},
		{op("contains", nil, lit("x"), op("list", nil, lit("x"), read)), "consumed\n", 5},
		{op("contains", nil, lit("x"), op("list", nil, lit("x"), bad)), "", 5},
		{op("contains", nil, lit("x"), op("list", nil, lit("x"), lit("y"))), "", 5},
		{chain, "a\nb\nc\nd\ne\nf\ng\nh\ni\nj\nk\nl\n", 23},
		{shadow, "1\n2\n3\n", 11},
		{add(add(lit(json.Number("1")), lit(json.Number("2"))), lit(json.Number("3"))), "", 5},
		{add(add(lit("a"), bad), read), "", 4},
	} {
		validate(tc.e)
		run := func(work *int) (string, string, string) {
			m := machine{work: work, preview: true, in: bufio.NewReader(strings.NewReader(tc.input + "tail\n"))}
			got, err := jsonObservation(func() any { return m.eval(tc.e, (&scope{}).child()) })
			return got, err, m.word("read_line", nil).(string)
		}
		budget := tc.work
		want, diag, next := run(&budget)
		got, err, after := run(nil)
		if got != want || err != diag || after != next || budget != 0 || strings.HasPrefix(diag, "E_LIMIT") {
			t.Fatalf("%s (%s): got %q / %q / %q, want %q / %q / %q, budget left %d", tc.e.Op, tc.input, got, err, after, want, diag, next, budget)
		}
	}
}

func TestRuntimeMalformedComb(t *testing.T) {
	for _, body := range []string{
		`{"op":"core","value":"range","operands":[]}`,
		`{"op":"core","value":"split","type":"List[Text]","operands":[{"op":"literal","value":"x"}]}`,
		`{"op":"contains","operands":[{"op":"literal","value":"x"},{"op":"list","operands":[{"op":"literal","value":"x"},null]}]}`,
		`{"op":"add","type":"Text","operands":[{"op":"add","operands":[]},{"op":"literal","value":"x"}]}`,
	} {
		_, err := jsonObservation(func() any {
			return loadProgram([]byte(`{"schema":"bir","version":2,"statements":[{"op":"print","expression":` + body + `}]}`))
		})
		if !strings.HasPrefix(err, "E_BIR:") {
			t.Fatalf("accepted malformed Comb %s: %q", body, err)
		}
	}
}

func TestRuntimeSplitConsumerAllocation(t *testing.T) {
	var m machine
	source := &expr{Op: "core", Type: "List[Text]", Value: "split", Operands: []*expr{
		{Op: "literal", Value: strings.Repeat("bee,🐝,", 1024)},
		{Op: "literal", Value: ","},
	}}
	index := &expr{Op: "index", Operands: []*expr{source, {Op: "literal", Value: json.Number("1")}}}
	validate(index)
	allocs := func(metered bool) float64 {
		budget := 0
		if metered {
			m.work = &budget
		} else {
			m.work = nil
		}
		return testing.AllocsPerRun(10, func() {
			budget = 5
			if m.eval(index, nil) != "🐝" {
				t.Fatal("wrong segment")
			}
		})
	}
	materialized, direct := allocs(true), allocs(false)
	if direct >= materialized {
		t.Fatalf("direct index used %.0f allocations, materialized split used %.0f", direct, materialized)
	}
}

func TestRuntimeRangeFailsBeforeIteration(t *testing.T) {
	steps := &expr{Op: "core", Value: "range", Operands: []*expr{{Op: "literal", Value: json.Number("18446744073709551616")}}}
	query := &expr{Op: "list_comp", Value: "i", Operands: []*expr{steps, {Op: "core", Value: "read_line"}}}
	validate(query)
	m := machine{in: bufio.NewReader(strings.NewReader("unread\n"))}
	_, err := jsonObservation(func() any { return m.eval(query, nil) })
	if err != "E_VALUE: range too large" || m.word("read_line", nil) != "unread" {
		t.Fatal("wrong range diagnostic or consumed body input", err)
	}
}

func TestFilteredListTail(t *testing.T) {
	program, _ := compileSource("tail.bee", `let data: List[Text] = read_json(read_input())
let matches = [s for s in data where s != ""]
let tail = matches[tally(matches) - 1] ?? "empty"
`, "0.38", nil)
	raw, err := json.Marshal(program)
	if err != nil {
		t.Fatal(err)
	}
	stmts := loadProgram(raw).Statements
	filter, tail := stmts[len(stmts)-2].Expression, stmts[len(stmts)-1].Expression
	env := (&scope{}).child()
	m := &machine{literals: map[json.Number]any{}}
	run := func() any {
		env.values["matches"] = m.eval(filter, env)
		return m.eval(tail, env)
	}
	env.values["data"] = []any{"", ""}
	if allocs := testing.AllocsPerRun(100, func() {
		if run() != "empty" {
			t.Fatal("empty result lost its fallback")
		}
	}); allocs != 0 {
		t.Fatalf("empty filter and tail allocated %.1f objects", allocs)
	}
	long := make([]any, 280)
	for i := range long {
		long[i] = "x"
	}
	long[279] = "z"
	for _, rows := range [][]any{{}, {"å"}, {"a", "🐝", ""}, long} {
		env.values["data"] = rows
		got := run()
		work := 10000
		m.work = &work
		if want := run(); got != want {
			t.Fatalf("got %v, metered %v", got, want)
		}
		m.work = nil
	}
}

func TestLastIndexRequiresSameListAndExactOffset(t *testing.T) {
	env := (&scope{}).child()
	env.values["xs"], env.values["ys"] = []any{"a", "b"}, []any{"only"}
	xs := &expr{Op: "name", Value: "xs"}
	count := &expr{Op: "core", Value: "len", Operands: []*expr{xs}}
	offset := &expr{Op: "sub", Operands: []*expr{count, {Op: "literal", Value: json.Number("1")}}}
	index := &expr{Op: "index", Operands: []*expr{xs, offset}}
	m := &machine{in: bufio.NewReader(strings.NewReader("a\ntail\n"))}
	budget := 5
	m.work = &budget
	if _, err := jsonObservation(func() any { return m.eval(index, env) }); !strings.HasPrefix(err, "E_LIMIT") {
		t.Fatalf("index ignored work budget: %s", err)
	}
	m.work = nil
	count.Operands[0] = &expr{Op: "name", Value: "ys"}
	if m.eval(index, env) != "a" {
		t.Fatal("index used the wrong list length")
	}
	count.Operands[0] = &expr{Op: "core", Value: "read_line"}
	if m.eval(index, env) != "a" || m.word("read_line", nil) != "tail" {
		t.Fatal("length input must execute exactly once")
	}
	count.Operands[0] = xs
	offset.Operands[1].Value = json.Number("2")
	if m.eval(index, env) != "a" {
		t.Fatal("index ignored offset")
	}
}

func TestRangeIntegersPreserveStorageAndBoundAllocations(t *testing.T) {
	var m machine
	const size = 4096
	n := integer(size)
	steps := &expr{Op: "core", Value: "range", Operands: []*expr{{Op: "literal", Value: json.Number("4096")}}}
	identity := &expr{Op: "list_comp", Value: "i", Operands: []*expr{steps, {Op: "name", Value: "i"}}}
	validate(identity)
	for _, tc := range []struct {
		name  string
		build func() []any
	}{
		{"materialized", func() []any { return m.word("range", []any{n}).([]any) }},
		{"streamed", func() []any { return m.eval(identity, nil).([]any) }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			first, second := tc.build(), tc.build()
			if len(first) != size || len(second) != size || first[255] != m.computedInteger(255) {
				t.Fatal("wrong range length or small-integer cache")
			}
			first[256].(*big.Int).SetInt64(-1)
			for i, value := range second {
				if value.(*big.Int).Int64() != int64(i) || i != 256 && !equal(value, first[i]) {
					t.Fatalf("integer %d aliased another slot", i)
				}
			}
			allocs := testing.AllocsPerRun(5, func() { tc.build() })
			t.Logf("4096 integers used %.0f allocations", allocs)
			if allocs > size/16 {
				t.Fatalf("4096 integers used %.0f allocations", allocs)
			}
		})
	}
}
