package main

import "strings"

type asciiDeletePlan struct {
	input *expr
	mask  [2]uint64
}

func asciiDeleteStep(e *expr) (byte, bool) {
	if (e.Op != "core" && e.Op != "builtin") || len(e.Operands) != 3 ||
		(e.Value != "str_replace" && e.Value != "replace") {
		return 0, false
	}
	from, to := e.Operands[1], e.Operands[2]
	if from.Op != "literal" || to.Op != "literal" || to.Value != "" {
		return 0, false
	}
	s, ok := from.Value.(string)
	if !ok || len(s) != 1 || s[0] >= 128 {
		return 0, false
	}
	return s[0], true
}

func (p *asciiDeletePlan) add(b byte) { p.mask[b>>6] |= uint64(1) << (b & 63) }

func (p *asciiDeletePlan) removes(b byte) bool {
	return b < 128 && p.mask[b>>6]&(uint64(1)<<(b&63)) != 0
}

// Removing single ASCII bytes never creates a new single-byte match. Gather
// only literal deletions; each other operation remains an ordinary expression.
func planASCIIDeletes(e *expr) *asciiDeletePlan {
	first, ok := asciiDeleteStep(e)
	if !ok {
		return nil
	}
	inside := e.Operands[0]
	if inside.delete != nil {
		p := *inside.delete
		p.add(first)
		return &p
	}
	second, ok := asciiDeleteStep(inside)
	if !ok {
		return nil
	}
	inside = inside.Operands[0]
	third, ok := asciiDeleteStep(inside)
	if !ok {
		return nil
	}
	p := &asciiDeletePlan{input: inside.Operands[0]}
	p.add(first)
	p.add(second)
	p.add(third)
	return p
}

func (p *asciiDeletePlan) apply(text string) string {
	for i := 0; i < len(text); i++ {
		if !p.removes(text[i]) {
			continue
		}
		var out strings.Builder
		out.WriteString(text[:i])
		segment := i + 1
		for j := segment; j < len(text); j++ {
			if p.removes(text[j]) {
				out.WriteString(text[segment:j])
				segment = j + 1
			}
		}
		out.WriteString(text[segment:])
		return out.String()
	}
	return text
}
