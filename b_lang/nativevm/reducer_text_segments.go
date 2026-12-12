package main

import (
	"bufio"
	"bytes"
	"io"
	"math/big"
	"slices"
	"strings"
)

type textSegmentCount struct {
	key, text string
	kind      uint8
}

const (
	countAllText uint8 = iota
	countTextPrefix
	countTextSuffix
	countTextSubstring
)

const maxTextSegmentFields = 32

// Fuse a fresh split feeding only pure count predicates. All other summaries,
// including metered execution, retain the ordinary evaluator and list.
func (m *machine) summarizeTextSegments(e *expr, s *scope) *object {
	source := e.Operands[0]
	if !isTextSplit(source) {
		return nil
	}
	d := e.Value.(map[string]any)
	binder := d["binder"].(string)
	fields := d["fields"].([]any)
	if len(fields) == 0 || len(fields) > maxTextSegmentFields {
		return nil
	}
	rules := make([]textSegmentCount, len(fields))
	seen := make(map[string]bool, len(fields))
	for i, field := range fields {
		f := field.([]any)
		key := f[0].(string)
		if f[1] != "count" || f[2] != nil || f[4] != nil || seen[key] {
			return nil
		}
		seen[key] = true
		var guard *expr
		if f[3] != nil {
			guard = e.Operands[numericIndex(f[3])]
		}
		rule, ok := planTextSegmentGuard(guard, binder)
		if !ok {
			return nil
		}
		rule.key = key
		rules[i] = rule
	}
	counts := m.countSplitSegments(source, s, rules)
	out := newObject()
	for i, rule := range rules {
		out.set(rule.key, big.NewInt(counts[i]))
	}
	return out
}

func isTextSplit(source *expr) bool {
	word, _ := source.Value.(string)
	return (source.Op == "core" || source.Op == "builtin") &&
		(word == "str_split" || word == "split") && len(source.Operands) == 2 && source.Type == "List[Text]"
}

func planTextSegmentGuard(guard *expr, binder string) (textSegmentCount, bool) {
	if guard == nil {
		return textSegmentCount{}, true
	}
	if len(guard.Operands) != 2 {
		return textSegmentCount{}, false
	}
	operation, _ := guard.Value.(string)
	row, literal := guard.Operands[0], guard.Operands[1]
	if guard.Op == "contains" {
		// The infix needle-in-row expression stores its operands in reverse
		// order from the text builtin. The split carrier guarantees Text.
		row, literal = literal, row
		operation = "str_contains"
	} else if guard.Op != "core" && guard.Op != "builtin" {
		return textSegmentCount{}, false
	}
	if row.Op != "name" || row.Value != binder || literal.Op != "literal" {
		return textSegmentCount{}, false
	}
	text, ok := literal.Value.(string)
	if !ok {
		return textSegmentCount{}, false
	}
	switch operation {
	case "str_starts", "starts_with":
		return textSegmentCount{text: text, kind: countTextPrefix}, true
	case "str_ends", "ends_with":
		return textSegmentCount{text: text, kind: countTextSuffix}, true
	case "str_contains", "contains":
		return textSegmentCount{text: text, kind: countTextSubstring}, true
	default:
		return textSegmentCount{}, false
	}
}

func (m *machine) countSplitSegments(source *expr, s *scope, rules []textSegmentCount) []int64 {
	text, sep := source.Operands[0], source.Operands[1]
	if delimiter, ok := sep.Value.(string); ok && sep.Op == "literal" && len(delimiter) > 0 && len(delimiter) <= 16 &&
		(text.Op == "core" || text.Op == "builtin") &&
		(text.Value == "stdin_text" || text.Value == "stdin_text_preview") && len(text.Operands) == 0 {
		// With direct input and a constant delimiter, no later expression
		// can observe the position while counting. Consume EOF before
		// returning a result, and retain the original input error.
		input := m.in
		if text.Value == "stdin_text_preview" {
			input = bufio.NewReaderSize(&previewTextReader{source: input}, previewTextBlockSize)
		}
		return countTextReader(input, delimiter, rules)
	}
	// Dynamic split operands still evaluate once and left-to-right.
	value := m.eval(text, s)
	separator := m.eval(sep, s).(string)
	if separator == "" {
		fail("E_VALUE: empty separator")
	}
	return countTextSegments(value.(string), separator, rules)
}

// Single-byte delimiters allow a vector scan without splitting UTF-8.
// The scalar implementation remains the authority for other predicates.
var countTextEdges func(string, byte, string, string) (int64, int64, int64)

func countTextSegments(rest, separator string, rules []textSegmentCount) []int64 {
	// Split and Count both consume non-overlapping separators. The split
	// retains a final segment, even on empty input or a trailing separator.
	if len(rules) == 1 && rules[0].kind == countAllText {
		return []int64{int64(strings.Count(rest, separator)) + 1}
	}
	if countTextEdges != nil && len(rest) >= 4096 && len(separator) == 1 {
		if counts := countEdgeRules(rest, separator[0], rules); counts != nil {
			return counts
		}
	}
	return scalarTextCounts(rest, separator, rules)
}

func countEdgeRules(text string, sep byte, rules []textSegmentCount) []int64 {
	if len(rules) > maxTextSegmentFields {
		return nil
	}
	// The vector kernel handles one prefix and one suffix per scan. Pair
	// distinct guards in declaration order, leaving unused edges empty.
	var prefixes, suffixes [maxTextSegmentFields]string
	p, s := prefixes[:0], suffixes[:0]
	for _, r := range rules {
		switch r.kind {
		case countAllText:
		case countTextPrefix:
			if r.text != "" && !slices.Contains(p, r.text) {
				p = append(p, r.text)
			}
		case countTextSuffix:
			if r.text != "" && !slices.Contains(s, r.text) {
				s = append(s, r.text)
			}
		default:
			return nil
		}
	}
	counts := make([]int64, len(rules))
	for i := 0; i < max(1, len(p), len(s)); i++ {
		total, before, after := countTextEdges(text, sep, prefixes[i], suffixes[i])
		for j, r := range rules {
			switch {
			case r.kind == countAllText || r.text == "":
				counts[j] = total
			case r.kind == countTextPrefix && r.text == prefixes[i]:
				counts[j] = before
			case r.kind == countTextSuffix && r.text == suffixes[i]:
				counts[j] = after
			}
		}
	}
	return counts
}

func scalarTextCounts(rest, separator string, rules []textSegmentCount) []int64 {
	counts := make([]int64, len(rules))
	for {
		part, next, found := strings.Cut(rest, separator)
		for i, r := range rules {
			if r.kind == countAllText ||
				r.kind == countTextPrefix && strings.HasPrefix(part, r.text) ||
				r.kind == countTextSuffix && strings.HasSuffix(part, r.text) ||
				r.kind == countTextSubstring && strings.Contains(part, r.text) {
				counts[i]++
			}
		}
		if !found {
			return counts
		}
		rest = next
	}
}

// ReadSlice avoids both an input-sized string and a slice of all segments.
// A segment larger than the reader's buffer can span several fragments.
func countTextReader(input *bufio.Reader, separator string, rules []textSegmentCount) []int64 {
	width := len(separator)
	last := separator[width-1]
	counts := make([]int64, len(rules))
	var pending []byte
	for {
		part, err := input.ReadSlice(last)
		if err == bufio.ErrBufferFull {
			pending = append(pending, part...)
			continue
		}
		if err == errInputUTF8 {
			// A direct split must report the same value error as read_input.
			fail("E_VALUE: %v", err)
		}
		if err != nil && err != io.EOF {
			fail("E_IO: %v", err)
		}
		if len(pending) != 0 {
			pending = append(pending, part...)
			part = pending
		}
		if err == nil {
			// The last byte alone is only a candidate, e.g. a bare LF
			// in a stream split on CRLF. Include it in the current record.
			if width > 1 && !bytes.HasSuffix(part, []byte(separator)) {
				if len(pending) == 0 {
					pending = append(pending, part...)
				}
				continue
			}
			part = part[:len(part)-width]
		}
		pending = pending[:0]
		for i, r := range rules {
			if r.kind == countAllText ||
				r.kind == countTextPrefix && bytes.HasPrefix(part, []byte(r.text)) ||
				r.kind == countTextSuffix && bytes.HasSuffix(part, []byte(r.text)) ||
				r.kind == countTextSubstring && bytes.Contains(part, []byte(r.text)) {
				counts[i]++
			}
		}
		if err == io.EOF {
			return counts
		}
	}
}
