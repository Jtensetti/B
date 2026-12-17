package main

import (
	"bufio"
	"encoding/json"
	"strings"
	"testing"
)

func splitFilter(input, sep, op, literal string) *expr {
	name := &expr{Op: "name", Value: "part"}
	split := &expr{Op: "core", Type: "List[Text]", Value: "str_split", Operands: []*expr{{Op: "literal", Value: input}, {Op: "literal", Value: sep}}}
	guard := &expr{Op: "cmp", Value: op, Operands: []*expr{name, {Op: "literal", Value: literal}}}
	return &expr{Op: "list_comp", Value: "part", Operands: []*expr{split, name, guard}}
}

func TestSplitFilterMatchesMetered(t *testing.T) {
	const source = `let line = read_input()
let parts = [s for s in cut_text(line, "::") where s != ""]
let hits = [s for s in cut_text(line, "::") where "å" == s]
let n = tally([s for s in cut_text(line, "::") where s != "å"])
let changed = [s + "!" for s in cut_text(line, "::") where s != ""]
let other = [s for s in cut_text(line, "::") where line != ""]
`
	for _, edition := range []string{"0.38", "0.39-preview"} {
		p, _ := compileSource("parts.bee", source, edition, nil)
		raw, err := json.Marshal(p)
		if err != nil {
			t.Fatal(err)
		}
		p = loadProgram(raw)
		scope := (&scope{}).child()
		for _, input := range []string{"", "::", ":::::", "å", "::å::::e\u0301::å::", "\x00::🚲", strings.Repeat("å::x::::", 500)} {
			scope.values["line"] = input
			for _, st := range p.Statements {
				if st.Op != "let" || st.Name == "line" {
					continue
				}
				run := func(work *int) (string, string) {
					m := machine{work: work, preview: edition == "0.39-preview", rules: p.Rules}
					return jsonObservation(func() any { return m.eval(st.Expression, scope) })
				}
				work := 50000
				got, diag := run(nil)
				want, err := run(&work)
				if diag != "" || err != "" || got != want {
					t.Fatalf("%s %s input length %d: %s %s", edition, st.Name, len(input), diag, err)
				}
			}
		}
	}
}

func TestSplitFilterEffectsAndBudget(t *testing.T) {
	list := splitFilter("", "", "!=", "")
	m := machine{in: bufio.NewReader(strings.NewReader("a//b/\n/\nlast\n"))}
	for i := range list.Operands[0].Operands {
		list.Operands[0].Operands[i] = &expr{Op: "core", Value: "read_line"}
	}
	if !equal(m.eval(list, nil), []any{"a", "b"}) || m.word("read_line", nil) != "last" {
		t.Fatal("split input evaluation order")
	}
	list = splitFilter("a/b", "/", "==", "")
	list.Operands[2].Operands[1] = &expr{Op: "core", Value: "read_line"}
	m.in = bufio.NewReader(strings.NewReader("a\na\nlast\n"))
	if !equal(m.eval(list, nil), []any{"a"}) || m.word("read_line", nil) != "last" {
		t.Fatal("dynamic comparison must run once per segment")
	}
	list = splitFilter("x", "", "!=", "")
	if _, diag := jsonObservation(func() any { return m.eval(list, nil) }); diag != "E_VALUE: empty separator" {
		t.Fatal(diag)
	}
	list = splitFilter("a//b/", "/", "!=", "")
	work := 5
	m.work = &work
	if _, diag := jsonObservation(func() any { return m.eval(list, nil) }); !strings.HasPrefix(diag, "E_LIMIT:") {
		t.Fatal("work accounting", diag)
	}
}

func TestSplitFilterCountDoesNotBoxEachSegment(t *testing.T) {
	var m machine
	list := splitFilter(strings.Repeat("x|y|", 64), "|", "==", "x")
	count := &expr{Op: "core", Value: "len", Operands: []*expr{list}}
	if !equal(m.eval(count, nil), integer(64)) {
		t.Fatal("unexpected tally")
	}
	if n := testing.AllocsPerRun(25, func() { m.eval(count, nil) }); n > 4 {
		t.Fatalf("tally allocated %.1f times", n)
	}
}

func TestSplitFilterStorage(t *testing.T) {
	var m machine
	for _, n := range []int{0, 1, 63, 64, 65, 8192} {
		input := strings.Repeat("å::", n) + strings.Repeat("::", 16384) + "🚲"
		got := m.eval(splitFilter(input, "::", "!=", ""), nil).([]any)
		if len(got) != n+1 || got[n] != "🚲" || cap(got) > 2*len(got) || n >= 1024 && cap(got) != len(got) {
			t.Fatalf("prefix %d: len=%d cap=%d", n, len(got), cap(got))
		}
		for i, v := range got[:n] {
			if v != "å" {
				t.Fatalf("wrong part at %d", i)
			}
		}
	}
}

func TestSplitFilterSparseTail(t *testing.T) {
	tail := "x|" + strings.Repeat("|", 16384) + "y"
	if countSplitMatches(tail, "|", "", false, true) != 0 {
		t.Fatal("expected sparse reservation to stop early")
	}
	var m machine
	e := splitFilter(strings.Repeat("x|", 72)+tail, "|", "!=", "")
	got := m.eval(e, nil).([]any)
	count := &expr{Op: "core", Value: "len", Operands: []*expr{e}}
	if len(got) != 74 || got[73] != "y" || !equal(m.eval(count, nil), integer(74)) {
		t.Fatal("lost late match after sparse tail")
	}
}

func TestSplitFilterConsecutiveSeparators(t *testing.T) {
	for _, sep := range []string{"|", "\x00", "::", "aa", "🚲"} {
		input := strings.Repeat("x"+sep, 73) + strings.Repeat(sep, 256) + "å" + sep + sep + "a:" + sep
		for _, op := range []string{"==", "!="} {
			for _, literal := range []string{"", "x", "å"} {
				var want []any
				for _, part := range strings.Split(input, sep) {
					if (part == literal) == (op == "==") {
						want = append(want, part)
					}
				}
				for _, preview := range []bool{false, true} {
					m := machine{preview: preview}
					if !equal(m.eval(splitFilter(input, sep, op, literal), nil), want) {
						t.Fatalf("separator %q, part %s %q, preview %v", sep, op, literal, preview)
					}
				}
			}
		}
	}
}

func BenchmarkSplitFilter(b *testing.B) {
	for _, tc := range []struct {
		name, input, sep, op, literal string
		n                             int
		tally                         bool
	}{
		{"Words", "auto  16 / 9", " ", "!=", "", 4, false},
		{"Dense", strings.Repeat("auto  16 / 9 ", 2048), " ", "!=", "", 8192, false},
		{"Sparse", strings.Repeat("|", 16384) + "x", "|", "!=", "", 1, false},
		{"Prefix", strings.Repeat("x|", 65) + strings.Repeat("|", 16383), "|", "!=", "", 65, false},
		{"SparseTail", strings.Repeat("x|", 73) + strings.Repeat("|", 16384) + "y", "|", "!=", "", 74, false},
		{"SparseMulti", strings.Repeat("x::", 73) + strings.Repeat("::", 16384) + "y", "::", "!=", "", 74, false},
		{"Log", strings.Repeat("ACK|NACK|WAIT|", 64), "|", "!=", "WAIT", 129, false},
		{"Count", strings.Repeat("🟢||🔴|", 64), "|", "==", "🟢", 64, true},
	} {
		b.Run(tc.name, func(b *testing.B) {
			var m machine
			e := splitFilter(tc.input, tc.sep, tc.op, tc.literal)
			if tc.tally {
				e = &expr{Op: "core", Value: "len", Operands: []*expr{e}}
			}
			got := m.eval(e, nil)
			if tc.tally && !equal(got, integer(tc.n)) || !tc.tally && len(got.([]any)) != tc.n {
				b.Fatal(got)
			}
			b.ReportAllocs()
			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				m.eval(e, nil)
			}
		})
	}
}
