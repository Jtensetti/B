package main

import (
	"math/big"
	"strings"
)

// A bounded plan contains only pure operations on the current text segment.
// Complex, dynamic, metered, or effectful expressions stay with the evaluator.
type compoundTextGuard struct {
	op          string
	leaf        textSegmentCount
	left, right *compoundTextGuard
}

func planCompoundTextGuard(e *expr, binder string, budget *int) (*compoundTextGuard, bool) {
	if *budget == 0 {
		return nil, false
	}
	(*budget)--
	if e != nil && (e.Op == "and" || e.Op == "or" || e.Op == "not") {
		arity := 2
		if e.Op == "not" {
			arity = 1
		}
		if len(e.Operands) != arity {
			return nil, false
		}
		left, ok := planCompoundTextGuard(e.Operands[0], binder, budget)
		if !ok {
			return nil, false
		}
		p := &compoundTextGuard{op: e.Op, left: left}
		if arity == 2 {
			p.right, ok = planCompoundTextGuard(e.Operands[1], binder, budget)
		}
		return p, ok
	}

	leaf, ok := planTextSegmentGuard(e, binder)
	return &compoundTextGuard{leaf: leaf}, ok
}

func (p *compoundTextGuard) matches(segment string) bool {
	switch p.op {
	case "and":
		return p.left.matches(segment) && p.right.matches(segment)
	case "or":
		return p.left.matches(segment) || p.right.matches(segment)
	case "not":
		return !p.left.matches(segment)
	}
	switch p.leaf.kind {
	case countTextPrefix:
		return strings.HasPrefix(segment, p.leaf.text)
	case countTextSuffix:
		return strings.HasSuffix(segment, p.leaf.text)
	case countTextSubstring:
		return strings.Contains(segment, p.leaf.text)
	default:
		return p.leaf.kind == countAllText
	}
}

func (m *machine) summarizeCompoundTextSegments(e *expr, s *scope) *object {
	source := e.Operands[0]
	if !isTextSplit(source) {
		return nil
	}
	d := e.Value.(map[string]any)
	binder := d["binder"].(string)
	fields := d["fields"].([]any)
	if len(fields) == 0 || len(fields) > 32 {
		return nil
	}
	rules := make([]*compoundTextGuard, len(fields))
	keys := make([]string, len(fields))
	seen := make(map[string]bool, len(fields))
	for i, field := range fields {
		f := field.([]any)
		key := f[0].(string)
		if f[1] != "count" || f[2] != nil || f[4] != nil || seen[key] {
			return nil
		}
		seen[key] = true
		keys[i] = key
		var guard *expr
		if f[3] != nil {
			guard = e.Operands[numericIndex(f[3])]
		}
		budget := 32
		var ok bool
		rules[i], ok = planCompoundTextGuard(guard, binder, &budget)
		if !ok {
			return nil
		}
	}

	// Preserve input and delimiter evaluation. Iterate the text without
	// allocating a split slice or dispatching a BIR predicate for each row.
	value := m.eval(source.Operands[0], s)
	separator := m.eval(source.Operands[1], s).(string)
	if separator == "" {
		fail("E_VALUE: empty separator")
	}
	counts := make([]int64, len(rules))
	rest := value.(string)
	for {
		part, next, found := strings.Cut(rest, separator)
		for i, rule := range rules {
			if rule.matches(part) {
				counts[i]++
			}
		}
		if !found {
			break
		}
		rest = next
	}
	out := newObject()
	for i, key := range keys {
		out.set(key, big.NewInt(counts[i]))
	}
	return out
}
