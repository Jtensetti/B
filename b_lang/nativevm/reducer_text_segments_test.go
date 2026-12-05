package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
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
	e.Operands[1].Value = "str_contains"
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
	}
	long := "å " + strings.Repeat("x", 12300) + " 日本"
	for _, sep := range []byte{'\n', ':', 0} {
		for _, data := range []string{"", long, long + string(sep), long + string(sep) + string(sep) + "å x 日本"} {
			input := bufio.NewReaderSize(strings.NewReader(data), 31)
			result := countTextReader(input, sep, rules)
			want := countTextSegments(data, string(sep), rules)
			if !slices.Equal(result, want) {
				t.Errorf("separator %q, len %d: stream %v, split %v", sep, len(data), result, want)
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
	countTextReader(input, '\n', []textSegmentCount{{kind: countAllText}})
}
