package main

import (
	"encoding/json"
	"math/big"
	"strings"
)

// Zero capacity keeps appends to separate empty lists independent.
var emptyListValue any = []any{}

// xs[tally(xs)-1] only repeats a pure read when both names are identical.
// In particular, do not fold a second function call or an arbitrary offset.
func isLastIndex(source, offset *expr) bool {
	if source.Op != "name" || offset.Op != "sub" || len(offset.Operands) != 2 {
		return false
	}
	size, one := offset.Operands[0], offset.Operands[1]
	if (size.Op != "core" && size.Op != "builtin") || size.Value != "len" ||
		len(size.Operands) != 1 || one.Op != "literal" || one.Value != json.Number("1") {
		return false
	}
	name, ok := source.Value.(string)
	return ok && size.Operands[0].Op == "name" && size.Operands[0].Value == name
}

// These are immutable Bee values like numericLiteral results. Accumulators
// must allocate their own storage. Keep the table local and lazy so that
// loading unused modules costs only one pointer each.
const smallIntegerCount = 256

func (m *machine) computedInteger(n int64) *big.Int {
	if uint64(n) >= smallIntegerCount {
		return big.NewInt(n)
	}
	if m.integers == nil {
		m.integers = new([smallIntegerCount]*big.Int)
	}
	if m.integers[n] == nil {
		m.integers[n] = big.NewInt(n)
	}
	return m.integers[n]
}

// Keep the cached prefix. Escaping indices beyond it need distinct, stable
// Ints, so use the same bounded blocks as JSON and packed list decoding.
func (m *machine) rangeInteger(i int, block *typedJSONIntBlocks) *big.Int {
	if i < smallIntegerCount {
		return m.computedInteger(int64(i))
	}
	return block.next(int64(i))
}

// Only specialize concrete values. Two magnitudes of at most 31 bits
// guarantee exact signed addition, subtraction and multiplication.
func (m *machine) binary(op string, a, b any) any {
	switch x := a.(type) {
	case *big.Int:
		if y, ok := b.(*big.Int); ok && x.BitLen() <= 31 && y.BitLen() <= 31 {
			switch op {
			case "add":
				return m.computedInteger(x.Int64() + y.Int64())
			case "sub":
				return m.computedInteger(x.Int64() - y.Int64())
			case "mul":
				return m.computedInteger(x.Int64() * y.Int64())
			}
		}
	}
	if x, ok := listItems(a); ok && op == "add" {
		y := mustList(b)
		out := make([]any, len(x)+len(y))
		copy(out, x)
		copy(out[len(x):], y)
		return out
	}
	return arithmetic(op, a, b)
}

// The whole list must be pure even after a match. If any element
// requires evaluation, evaluate the entire list in the ordinary order.
func containsTextLiteral(needle any, list *expr) (bool, bool) {
	text, ok := needle.(string)
	if !ok || list.Op != "list" {
		return false, false
	}
	found := false
	for _, item := range list.Operands {
		if item == nil || item.Op != "literal" {
			return false, false
		}
		v, ok := item.Value.(string)
		if !ok {
			return false, false
		}
		found = found || v == text
	}
	return found, true
}

// Consume the two split operands exactly once in ordinary argument order.
// The delimiter check precedes the text assertion, just as in word.
func (m *machine) splitInput(e *expr, s *scope) (string, string) {
	v := m.eval(e.Operands[0], s)
	sep := m.eval(e.Operands[1], s).(string)
	if sep == "" {
		fail("E_VALUE: empty separator")
	}
	return v.(string), sep
}

func splitItem(text, sep string, n *big.Int) any {
	if !n.IsInt64() {
		return nil
	}
	idx := n.Int64()
	if idx < 0 {
		idx += int64(strings.Count(text, sep)) + 1
		if idx < 0 {
			return nil
		}
	}
	for idx > 0 {
		_, tail, ok := strings.Cut(text, sep)
		if !ok {
			return nil
		}
		text = tail
		idx--
	}
	item, _, _ := strings.Cut(text, sep)
	return item
}

// Collect the right operands of a bounded left-associated chain. Evaluate
// each operand exactly once. A misleading Text annotation still takes the
// dynamic arithmetic route when the first value isn't text.
func (m *machine) concat(e *expr, s *scope) any {
	var rights [7]*expr
	n := 0
	for n < len(rights) && e != nil && e.Op == "add" && len(e.Operands) == 2 {
		rights[n] = e.Operands[1]
		n++
		e = e.Operands[0]
	}
	v := m.eval(e, s)
	first, ok := v.(string)
	if !ok {
		for i := n - 1; i >= 0; i-- {
			v = m.binary("add", v, m.eval(rights[i], s))
		}
		return v
	}
	var parts [len(rights) + 1]string
	parts[0] = first
	for i := n - 1; i >= 0; i-- {
		parts[n-i] = m.eval(rights[i], s).(string)
	}
	return strings.Join(parts[:n+1], "")
}

// A split produces Text. Only a bare binder compared with a text literal
// can bypass the guard and item evaluations here.
func splitComparison(guard *expr, binder string) (literal string, equal, ok bool) {
	if guard == nil || guard.Op != "cmp" || len(guard.Operands) != 2 || (guard.Value != "==" && guard.Value != "!=") {
		return "", false, false
	}
	a, b := guard.Operands[0], guard.Operands[1]
	if a.Op == "literal" {
		a, b = b, a
	}
	if a.Op != "name" || a.Value != binder || b.Op != "literal" {
		return "", false, false
	}
	literal, ok = b.Value.(string)
	return literal, guard.Value == "==", ok
}

func countSplitMatches(text, sep, literal string, equal, forStorage bool) int {
	count, skipped := 0, 0
	for {
		head, tail, more := strings.Cut(text, sep)
		if (head == literal) == equal {
			count++
		} else if forStorage {
			// A sparse tail costs more to scan twice than to grow normally.
			// Only abandon a reservation, never a requested tally.
			skipped++
			if skipped >= 128 && skipped/4 >= count {
				return 0
			}
		}
		if !more {
			return count
		}
		text = tail
	}
}

func (m *machine) filterSplit(text, sep, literal string, equal, countOnly bool) any {
	if countOnly {
		return m.computedInteger(int64(countSplitMatches(text, sep, literal, equal, false)))
	}
	var xs []any
	tried := false
	for {
		head, tail, more := strings.Cut(text, sep)
		if (head == literal) == equal {
			// Count only after enough hits to justify a second scan.
			// Reserving every segment can waste most of a sparse list.
			if len(xs) >= 64 && len(xs) == cap(xs) && !tried {
				tried = true
				if n := countSplitMatches(text, sep, literal, equal, true); n > 0 {
					full := make([]any, len(xs), len(xs)+n)
					copy(full, xs)
					xs = full
					more = n > 1
				}
			}
			xs = append(xs, head)
		} else if head == "" && more {
			// Each adjacent separator yields another rejected empty part.
			if len(sep) == 1 {
				for len(tail) > 0 && tail[0] == sep[0] {
					tail = tail[1:]
				}
			} else {
				for strings.HasPrefix(tail, sep) {
					tail = tail[len(sep):]
				}
			}
		}
		if !more {
			break
		}
		text = tail
	}
	if xs == nil {
		return emptyListValue
	}
	return xs
}
