package main

import (
	"encoding/json"
	"io"
	"math/big"
	"strconv"
)

// Bytes have a finite domain. For a strict subset of pure reducers, evaluate
// guards at most 256 times and stream the input without boxing each octet.
type bytePredicate func(byte) bool

func planBytePredicate(e *expr, binder string, depth int) bytePredicate {
	if e == nil || depth == 0 || e.Type != "Bool" {
		return nil
	}
	if (e.Op == "and" || e.Op == "or") && len(e.Operands) == 2 {
		left := planBytePredicate(e.Operands[0], binder, depth-1)
		right := planBytePredicate(e.Operands[1], binder, depth-1)
		if left == nil || right == nil {
			return nil
		}
		if e.Op == "and" {
			return func(b byte) bool { return left(b) && right(b) }
		}
		return func(b byte) bool { return left(b) || right(b) }
	}
	if e.Op == "not" && len(e.Operands) == 1 {
		inner := planBytePredicate(e.Operands[0], binder, depth-1)
		if inner != nil {
			return func(b byte) bool { return !inner(b) }
		}
		return nil
	}
	if e.Op != "cmp" || len(e.Operands) != 2 {
		return nil
	}
	value, limit := e.Operands[0], e.Operands[1]
	if !isByteBinder(value, binder) || limit == nil || limit.Op != "literal" || limit.Type != "Int" {
		return nil
	}
	number, ok := limit.Value.(json.Number)
	operator, isOp := e.Value.(string)
	if !ok || !isOp {
		return nil
	}
	want, err := strconv.ParseInt(string(number), 10, 64)
	test := relation(operator)
	if err != nil || test == nil {
		return nil
	}
	return func(b byte) bool {
		order := 0
		if int64(b) < want {
			order = -1
		} else if int64(b) > want {
			order = 1
		}
		return test(order)
	}
}

func isByteBinder(e *expr, binder string) bool {
	return e != nil && e.Op == "name" && e.Value == binder && e.Type == "Int" && len(e.Operands) == 0
}

func (m *machine) summarizeInputOctets(e *expr) *object {
	source := e.Operands[0]
	// The reference and standalone compilers encode the same input word
	// differently. Both operations resolve to machine.word at evaluation.
	if (source.Op != "core" && source.Op != "builtin") || source.Value != "stdin_bytes" || source.Type != "List[Int]" || len(source.Operands) != 0 {
		return nil
	}
	d := e.Value.(map[string]any)
	binder := d["binder"].(string)
	fields := d["fields"].([]any)
	if len(fields) == 0 || len(fields) > 32 {
		return nil
	}
	type row struct {
		key       string
		weight    int64
		predicate bytePredicate
	}
	rows := make([]row, len(fields))
	seen := make(map[string]bool, len(fields))
	for i, field := range fields {
		f := field.([]any)
		key := f[0].(string)
		if f[4] != nil || seen[key] {
			return nil
		}
		seen[key] = true
		r := &rows[i]
		r.key = key
		switch f[1] {
		case "count":
			if f[2] != nil {
				return nil
			}
			r.weight = 1
		case "sum":
			if f[2] == nil || !isByteBinder(e.Operands[numericIndex(f[2])], binder) {
				return nil
			}
		default:
			return nil
		}
		if f[3] != nil {
			r.predicate = planBytePredicate(e.Operands[numericIndex(f[3])], binder, 4)
			if r.predicate == nil {
				return nil
			}
		}
	}

	// Separate lanes avoid repeatedly updating the same counter on inputs
	// with long runs of an identical byte. Space is fixed for any input size.
	var lanes [4][256]uint64
	buf := make([]byte, 64<<10)
	for {
		n, err := m.in.Read(buf)
		data := buf[:n]
		i := 0
		for ; i+3 < len(data); i += 4 {
			fourth := data[i+3]
			lanes[0][data[i]]++
			lanes[1][data[i+1]]++
			lanes[2][data[i+2]]++
			lanes[3][fourth]++
		}
		for _, b := range data[i:] {
			lanes[0][b]++
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			fail("E_IO: %v", err)
		}
	}
	var frequencies [256]uint64
	for i := range frequencies {
		frequencies[i] = lanes[0][i] + lanes[1][i] + lanes[2][i] + lanes[3][i]
	}
	out := newObject()
	for _, r := range rows {
		total := new(big.Int)
		var count, weight big.Int
		for i, n := range frequencies {
			if n == 0 || r.predicate != nil && !r.predicate(byte(i)) {
				continue
			}
			count.SetUint64(n)
			if r.weight == 0 {
				count.Mul(&count, weight.SetInt64(int64(i)))
			}
			total.Add(total, &count)
		}
		out.set(r.key, total)
	}
	return out
}
