package main

import (
	"encoding/json"
	"strconv"
)

// A cell is a min or max of any subset of the three predecessors and a
// constant (e.g. a floor). Derive two forms, one for each symbol comparison.
// Cost shifting distributes over min and max. A repeated predecessor only
// needs its cheapest/most expensive offset. No input is sampled to infer this.
const (
	above = iota
	beside
	diagonal
	constant
)

type rowForm struct {
	mask uint8
	op   string
	cost [4]int64
}

func singleTerm(index int, value int64) rowForm {
	f := rowForm{mask: 1 << index}
	f.cost[index] = value
	return f
}

// Restrict every normalized offset to a signed 30-bit magnitude. Intermediate
// expressions are exact Int operations and normalization itself cannot wrap.
const rowLimit = 1<<30 - 1

func combineTerms(op string, a, b rowForm) rowForm {
	if a.mask == 0 || b.mask == 0 {
		return rowForm{}
	}
	if op == "add" || op == "sub" {
		if op == "add" && a.mask == 1<<constant {
			a, b = b, a
		}
		if b.mask != 1<<constant {
			return rowForm{}
		}
		offset := b.cost[constant]
		if op == "sub" {
			offset = -offset
		}
		for i := range a.cost {
			if a.mask&(1<<i) != 0 {
				c := a.cost[i] + offset
				if c < -rowLimit || c > rowLimit {
					return rowForm{}
				}
				a.cost[i] = c
			}
		}
		return a
	}
	if (op != "min" && op != "max") || (a.op != "" && a.op != op) || (b.op != "" && b.op != op) {
		return rowForm{}
	}
	for i, v := range b.cost {
		if b.mask&(1<<i) == 0 {
			continue
		}
		if a.mask&(1<<i) == 0 || (op == "min" && v < a.cost[i]) || (op == "max" && v > a.cost[i]) {
			a.cost[i] = v
		}
	}
	a.mask |= b.mask
	if a.mask&(a.mask-1) != 0 {
		a.op = op
	}
	return a
}

func rowLiteral(e *expr) (int64, bool) {
	neg := e.Op == "neg"
	if neg {
		e = e.Operands[0]
	}
	if e.Op != "literal" {
		return 0, false
	}
	raw, ok := e.Value.(json.Number)
	if !ok || len(raw) > 12 {
		return 0, false
	}
	v, err := strconv.ParseInt(string(raw), 10, 64)
	if neg {
		v = -v
	}
	return v, err == nil && v >= -rowLimit && v <= rowLimit
}

func rowNumber(e *expr, n int64) bool {
	v, ok := rowLiteral(e)
	return ok && v == n
}

func rowName(e *expr, name string) bool { return e.Op == "name" && e.Value == name }
func rowCore(e *expr, op string) bool   { return (e.Op == "core" || e.Op == "builtin") && e.Value == op }
func rowLen(e *expr, name string) bool  { return rowCore(e, "len") && rowName(e.Operands[0], name) }
func rowStep(e *expr, name, op string) bool {
	return e.Op == op && rowName(e.Operands[0], name) && rowNumber(e.Operands[1], 1)
}

// The caller proves that index expressions stay in bounds, so coalesce's
// default is unreachable. The raw integer arrays cannot contain None.
func rowIndex(e *expr, list string) *expr {
	if e.Op == "coalesce" {
		e = e.Operands[0]
	}
	if e.Op == "index" && rowName(e.Operands[0], list) {
		return e.Operands[1]
	}
	return nil
}

type cellCompiler struct {
	prev, symbol, other, column string
	locals                      map[string]rowForm
	same                        bool
}

func (c *cellCompiler) comparison(x, y *expr) bool {
	i := rowIndex(y, c.other)
	return rowName(x, c.symbol) && i != nil && rowStep(i, c.column, "sub")
}

func (c *cellCompiler) form(e *expr, depth int) rowForm {
	if depth == 0 {
		return rowForm{}
	}
	if n, ok := rowLiteral(e); ok {
		return singleTerm(constant, n)
	}
	if i := rowIndex(e, c.prev); i != nil {
		switch {
		case rowName(i, c.column):
			return singleTerm(above, 0)
		case rowStep(i, c.column, "sub"):
			return singleTerm(diagonal, 0)
		}
	}
	a := e.Operands
	switch e.Op {
	case "name":
		name, _ := e.Value.(string)
		return c.locals[name]
	case "add", "sub":
		return combineTerms(e.Op, c.form(a[0], depth-1), c.form(a[1], depth-1))
	case "core", "builtin":
		if rowCore(e, "min") || rowCore(e, "max") {
			return combineTerms(e.Value.(string), c.form(a[0], depth-1), c.form(a[1], depth-1))
		}
	case "conditional":
		test := a[0]
		if test.Op == "cmp" && (test.Value == "==" || test.Value == "!=") {
			x, y := test.Operands[0], test.Operands[1]
			if c.comparison(x, y) || c.comparison(y, x) {
				if (test.Value == "==") == c.same {
					return c.form(a[1], depth-1)
				}
				return c.form(a[2], depth-1)
			}
		}
	}
	return rowForm{}
}

// Lower a recursive list builder to a forward scan. The head and next
// accumulator must denote the same local, and all earlier lets must be
// side-effect-free, total integer expressions, even when unused.
func compileCell(f *stmt, same bool) rowForm {
	p := f.Parameters
	c := cellCompiler{p[0].Name, p[1].Name, p[2].Name, p[3].Name,
		map[string]rowForm{p[4].Name: singleTerm(beside, 0)}, same}
	body := rowUnguard(f.Expression, "List[Int]")
	if !rowLoop(body, c.column, c.other) || !emptyRow(body.Operands[1]) {
		return rowForm{}
	}
	e := body.Operands[2]
	for e.Op == "bind" || e.Op == "let_expr" {
		key, _ := e.Value.(string)
		if key == "" || key == f.Name || rowShadows(f, key) || len(c.locals) > 64 {
			return rowForm{}
		}
		if _, used := c.locals[key]; used {
			return rowForm{}
		}
		v := c.form(e.Operands[0], 48)
		if v.mask == 0 {
			return rowForm{}
		}
		c.locals[key] = v
		e = e.Operands[1]
	}
	head, tail := rowCons(e)
	if head == nil || head.Op != "name" || !rowCallTo(tail, f.Name, 5) {
		return rowForm{}
	}
	key, _ := head.Value.(string)
	a := tail.Operands[1:]
	if !rowName(a[0], c.prev) || !rowName(a[1], c.symbol) || !rowName(a[2], c.other) ||
		!rowStep(a[3], c.column, "add") || !rowName(a[4], key) {
		return rowForm{}
	}
	return c.locals[key]
}
