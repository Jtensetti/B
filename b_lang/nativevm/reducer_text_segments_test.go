package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"math/rand"
	"slices"
	"strings"
	"testing"
)

func textSegmentSummary(input, separator string) *expr {
	pred := func(word, needle string) *expr {
		return &expr{Op: "core", Value: word, Operands: []*expr{{Op: "name", Value: "line"}, {Op: "literal", Value: needle}}}
	}
	return &expr{
		Op: "summarize", Value: map[string]any{"binder": "line", "fields": []any{
			[]any{"prefix", "count", nil, json.Number("1"), nil},
			[]any{"suffix", "count", nil, json.Number("2"), nil},
			[]any{"total", "count", nil, nil, nil},
		}},
		Operands: []*expr{
			{Op: "core", Type: "List[Text]", Value: "str_split",
				Operands: []*expr{{Op: "literal", Value: input}, {Op: "literal", Value: separator}}},
			pred("str_starts", "Å"), pred("str_ends", "サービス"),
		},
	}
}

func TestFusedTextSummaryMatchesOrdinaryEvaluator(t *testing.T) {
	for _, separator := range []string{"\n", "::", "離", "\r\n"} {
		for _, parts := range [][]string{
			{}, {""}, {"", ""}, {"", "Åサービス", "go", "サービス", "Å", ""}, {"サービス"},
		} {
			e := textSegmentSummary(strings.Join(parts, separator), separator)
			fast := (&machine{}).summarizeTextSegments(e, &scope{})
			work := 200
			base := (&machine{work: &work}).summarize(e, &scope{})
			if fast == nil || !equal(fast, base) || work == 200 {
				t.Fatalf("parts %q / %q: fast=%v base=%v work=%d", parts, separator, fast, base, work)
			}
		}
	}

	e := textSegmentSummary("Å", ",")
	e.Operands[1].Value = "str_lower"
	if (&machine{}).summarizeTextSegments(e, &scope{}) != nil {
		t.Fatal("an unsupported predicate must go through the ordinary evaluator")
	}
	e = textSegmentSummary("Å", ",")
	e.Value.(map[string]any)["fields"].([]any)[1].([]any)[0] = "prefix"
	if (&machine{}).summarizeTextSegments(e, &scope{}) != nil {
		t.Fatal("duplicate historical labels must retain the ordinary evaluator")
	}
}

func TestFusedTextSummaryStillRejectsEmptySeparator(t *testing.T) {
	defer func() {
		r, ok := recover().(fault)
		if !ok || !strings.Contains(r.msg, "empty separator") {
			t.Fatalf("wrong failure for empty separator: %v", r)
		}
	}()
	(&machine{}).summarize(textSegmentSummary("Å", ""), &scope{})
}

func TestTextSummaryReaderMatchesSplitAcrossBuffers(t *testing.T) {
	rules := []textSegmentCount{
		{kind: countAllText},
		{kind: countTextPrefix, text: "å "},
		{kind: countTextSuffix, text: " 日本"},
		{kind: countTextSuffix, text: ""},
		{kind: countTextSubstring, text: "å "},
		{kind: countTextSubstring, text: "日本"},
		{kind: countTextSubstring, text: ""},
	}
	long := "å " + strings.Repeat("x", 12300) + " 日本"
	for _, sep := range []string{"\n", ":", "\x00", "\r\n", "::", "离", "ababa"} {
		for _, data := range []string{"", long, long + sep, long + sep + sep + "å x 日本"} {
			input := bufio.NewReaderSize(strings.NewReader(data), 31)
			result := countTextReader(input, sep, rules)
			want := countTextSegments(data, sep, rules)
			if !slices.Equal(result, want) {
				t.Errorf("separator %q, len %d: stream %v, split %v", sep, len(data), result, want)
			}
		}
	}
}

func TestTextSummaryReaderMatchesMixedAndOverlappingDelimiters(t *testing.T) {
	rules := []textSegmentCount{
		{kind: countAllText}, {kind: countTextPrefix, text: "xx"}, {kind: countTextSuffix, text: "b"},
	}
	rng := rand.New(rand.NewSource(1725))
	for _, sep := range []string{"\r\n", "aa", "ababa", "離", "<END>"} {
		for i := 0; i < 80; i++ {
			choices := []string{"a", "b", "xx", "\n", "離", sep, sep[len(sep)-1:]}
			var stream strings.Builder
			for range i {
				stream.WriteString(choices[rng.Intn(len(choices))])
			}
			data := stream.String()
			got := countTextReader(bufio.NewReaderSize(strings.NewReader(data), 17), sep, rules)
			want := countTextSegments(data, sep, rules)
			if !slices.Equal(got, want) {
				t.Fatalf("separator %q, stream %q: got %v, want %v", sep, data, got, want)
			}
		}
	}
}

type textReadFailure struct{}

func (textReadFailure) Read([]byte) (int, error) { return 0, errors.New("fixture interruption") }

func TestTextSummaryReaderReportsInputError(t *testing.T) {
	defer func() {
		r, ok := recover().(fault)
		if !ok || !strings.Contains(r.msg, "E_IO: fixture interruption") {
			t.Fatalf("wrong failure after first line: %v", r)
		}
	}()
	input := bufio.NewReader(io.MultiReader(strings.NewReader("INFO done\n"), textReadFailure{}))
	countTextReader(input, "\n", []textSegmentCount{{kind: countAllText}})
}

func TestFusedCompoundTextGuardMatchesMeteredWithFallback(t *testing.T) {
	e := textSegmentSummary("Åサービス\nサービス\nÅ", "\n")
	and := &expr{Op: "and", Operands: []*expr{e.Operands[1], e.Operands[2]}}
	not := &expr{Op: "not", Operands: []*expr{e.Operands[1]}}
	e.Operands[1] = &expr{Op: "or", Operands: []*expr{and, not}}
	fast := (&machine{}).summarizeCompoundTextSegments(e, &scope{})
	work := 200
	base := (&machine{work: &work}).summarize(e, &scope{})
	if fast == nil || !equal(fast, base) {
		t.Fatalf("compiled and metered results differ: %v vs %v", fast, base)
	}

	e.Operands[1] = &expr{Op: "or", Operands: []*expr{and, {Op: "core", Value: "read_line"}}}
	if (&machine{}).summarizeCompoundTextSegments(e, &scope{}) != nil {
		t.Fatal("effectful operand must prevent fusion")
	}
	e.Operands[1] = not
	for range 33 {
		e.Operands[1] = &expr{Op: "not", Operands: []*expr{e.Operands[1]}}
	}
	if (&machine{}).summarizeCompoundTextSegments(e, &scope{}) != nil {
		t.Fatal("large expression must retain the ordinary evaluator")
	}
}

// A fixed, public diagnostic for dispatch overhead on UTF-8 product records.
// Compare the portable and native builds with Go 1.24 and identical input:
// go test -run '^$' -bench '^BenchmarkSegmentCounts$' -benchtime=500ms -count=3 -cpu=1
// Repeat with -tags bee_native_cabi. This is separate from the locked series.
func BenchmarkSegmentCounts(b *testing.B) {
	text := strings.Repeat("SÅLD 1234 Göteborg pris=17,50 kr|NY Malmö nr=76|SÅLD Örebro blå|", 8192)
	for _, test := range []struct {
		name  string
		rules []textSegmentCount
	}{
		{"total", []textSegmentCount{{kind: countAllText}}},
		{"prefix", []textSegmentCount{{kind: countTextPrefix, text: "NY"}}},
		{"mixed", []textSegmentCount{
			{kind: countTextSuffix, text: " blå"},
			{kind: countTextPrefix, text: "SÅLD "},
			{kind: countTextSuffix, text: "pris=17,50 kr"},
			{kind: countAllText},
		}},
	} {
		b.Run(test.name, func(b *testing.B) {
			b.SetBytes(int64(len(text)))
			b.ReportAllocs()
			for i := 0; i < b.N; i++ {
				countTextSegments(text, "|", test.rules)
			}
		})
	}
}

func TestPreviewSplitReportsSameInvalidTextAsOrdinaryInput(t *testing.T) {
	summary := textSegmentSummary("", "\n")
	read := &expr{Op: "core", Type: "Text", Value: "stdin_text_preview"}
	split := summary.Operands[0]
	split.Operands[0] = read
	rows := &expr{Op: "list_comp", Type: "List[Text]", Value: "row",
		Operands: []*expr{split, {Op: "name", Value: "row", Type: "Text"}}}
	tally := &expr{Op: "core", Type: "Int", Value: "len", Operands: []*expr{rows}}
	for _, data := range []string{"a\xffb", strings.Repeat("x\n", previewTextBlockSize) + "\xf0\x9f\x90"} {
		for _, expression := range []*expr{read, summary, tally} {
			for _, metered := range []bool{false, true} {
				m := machine{preview: true, in: bufio.NewReader(strings.NewReader(data))}
				if metered {
					work := 100
					m.work = &work
				}
				_, err := jsonObservation(func() any { return m.eval(expression, &scope{}) })
				if err != "E_VALUE: invalid UTF-8 in read_input" {
					t.Fatalf("%s, metered %v: got %q", expression.Op, metered, err)
				}
			}
		}
	}
}
