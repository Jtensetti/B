package main

import (
	"cmp"
	"encoding/json"
	"math"
	"math/big"
)

// A fold cell borrows the current input block only for one reduction.
// Values outside the machine word use the same exact arithmetic as the VM.
type foldCell struct {
	n    int64
	wide *big.Int
	text []byte
	flag bool
}
type foldRow [32]foldCell

// Conditions may only inspect cells that the scanner and the ordinary
// record guard both validate. Once streaming starts there is no rewind.
type foldTest func(*foldRow) bool

type foldSelection struct {
	condition *expr
	test      foldTest
	matched   int64
	sums      []int
}

type foldResult struct {
	key              string
	field, selection int
	partial          int64
	total            big.Int
}

type recordFold struct {
	scanner *foldScanner
	groups  []foldSelection
	results []foldResult
	count   int64
	row     foldRow
}

func (s *foldResult) add(c *foldCell) {
	if c.wide != nil {
		s.total.Add(&s.total, c.wide)
		return
	}
	sum := s.partial + c.n
	if (sum^s.partial)&(sum^c.n) < 0 {
		// Commit the previous exact partial before a signed overflow.
		var chunk big.Int
		s.total.Add(&s.total, chunk.SetInt64(s.partial))
		s.partial = c.n
		return
	}
	s.partial = sum
}

func (p *recordFold) accept() {
	p.count++
	for i := range p.groups {
		g := &p.groups[i]
		if g.test != nil && !g.test(&p.row) {
			continue
		}
		g.matched++
		for _, k := range g.sums {
			s := &p.results[k]
			s.add(&p.row[s.field])
		}
	}
}

func (p *recordFold) result() *object {
	report := newObject()
	for i := range p.results {
		r := &p.results[i]
		if r.field < 0 {
			r.total.SetInt64(p.groups[r.selection].matched)
		} else {
			r.total.Add(&r.total, big.NewInt(r.partial))
		}
		report.set(r.key, &r.total)
	}
	return report
}

func (p *foldScanner) column(e *expr, binder string) (uint8, bool) {
	f := planRowField(e, binder)
	index, ok := p.columns[f.key]
	return index, ok && f.valid && len(e.Operands[0].Operands) == 0 && len(e.Type) > 0 && p.kinds[index] == e.Type[0] &&
		(e.Type == "Int" || e.Type == "Text" || e.Type == "Bool")
}

func (p *foldScanner) predicate(e *expr, binder string, depth int) foldTest {
	if e == nil || depth == 0 {
		return nil
	}
	if e.Op == "not" && len(e.Operands) == 1 {
		inner := p.predicate(e.Operands[0], binder, depth-1)
		if inner == nil {
			return nil
		}
		return func(r *foldRow) bool { return !inner(r) }
	}
	if (e.Op == "and" || e.Op == "or") && len(e.Operands) == 2 {
		left, right := p.predicate(e.Operands[0], binder, depth-1), p.predicate(e.Operands[1], binder, depth-1)
		if left == nil || right == nil {
			return nil
		}
		if e.Op == "and" {
			return func(r *foldRow) bool { return left(r) && right(r) }
		}
		return func(r *foldRow) bool { return left(r) || right(r) }
	}
	if i, ok := p.column(e, binder); ok && e.Type == "Bool" {
		return func(r *foldRow) bool { return r[i].flag }
	}
	if e.Op != "cmp" || len(e.Operands) != 2 {
		return nil
	}
	field, lit := e.Operands[0], e.Operands[1]
	slot, ok := p.column(field, binder)
	if !ok || lit == nil {
		return nil
	}
	op, _ := e.Value.(string)
	if field.Type == "Int" {
		return p.intTest(slot, op, lit, binder)
	}
	if lit.Op != "literal" || len(lit.Operands) != 0 || (op != "==" && op != "!=") {
		return nil
	}
	eq := op == "=="
	if field.Type == "Text" {
		v, ok := lit.Value.(string)
		if !ok {
			return nil
		}
		return func(r *foldRow) bool { return (string(r[slot].text) == v) == eq }
	}
	if field.Type == "Bool" {
		v, ok := lit.Value.(bool)
		if !ok {
			return nil
		}
		return func(r *foldRow) bool { return (r[slot].flag == v) == eq }
	}
	return nil
}

func (c *foldCell) integer(scratch *big.Int) *big.Int {
	if c.wide != nil {
		return c.wide
	}
	return scratch.SetInt64(c.n)
}

func (p *foldScanner) intTest(slot uint8, op string, lit *expr, binder string) foldTest {
	neg := lit.Op == "neg" && len(lit.Operands) == 1
	if neg {
		lit = lit.Operands[0]
	}
	test := relation(op)
	if lit == nil || test == nil {
		return nil
	}
	if j, ok := p.column(lit, binder); ok && lit.Type == "Int" {
		return func(r *foldRow) bool {
			a, b := &r[slot], &r[j]
			if a.wide == nil && b.wide == nil && (!neg || b.n != math.MinInt64) {
				y := b.n
				if neg {
					y = -y
				}
				return test(cmp.Compare(a.n, y))
			}
			// Negate a private copy. Other predicates or sums may still read b.
			var x, y big.Int
			rhs := b.integer(&y)
			if neg {
				rhs = y.Neg(rhs)
			}
			return test(a.integer(&x).Cmp(rhs))
		}
	}
	if lit.Op != "literal" || len(lit.Operands) != 0 {
		return nil
	}
	raw, ok := lit.Value.(json.Number)
	if !ok || len(raw) > 256 {
		return nil
	}
	bound, ok := new(big.Int).SetString(string(raw), 10)
	if !ok {
		return nil
	}
	if neg {
		bound.Neg(bound)
	}
	if !bound.IsInt64() {
		// Every narrow number is on the same side of this literal.
		narrow := test(-bound.Sign())
		return func(r *foldRow) bool {
			if r[slot].wide == nil {
				return narrow
			}
			return test(r[slot].wide.Cmp(bound))
		}
	}
	v := bound.Int64()
	return func(r *foldRow) bool {
		c := &r[slot]
		if c.wide != nil {
			return test(c.wide.Cmp(bound))
		}
		return test(cmp.Compare(c.n, v))
	}
}
