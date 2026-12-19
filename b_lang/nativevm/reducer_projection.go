package main

import (
	"encoding/json"
	"math/big"
)

// A list of exact integers used only by sum and len needs no backing slice.
// A single non-reducing read, even in a contract or a shadowed scope, keeps
// the ordinary list. Build the use index once and only for eligible programs.
type projectionUses map[string]bool

func (u projectionUses) scan(e *expr, reduction bool) {
	if e == nil {
		return
	}
	if e.Op == "name" {
		if name, ok := e.Value.(string); ok {
			allowed, seen := u[name]
			u[name] = (!seen || allowed) && reduction && e.Type == "List[Int]"
		}
		return
	}
	direct := (e.Op == "core" || e.Op == "builtin") && len(e.Operands) == 1 &&
		(e.Value == "len" || e.Value == "sum")
	for _, child := range e.Operands {
		u.scan(child, direct)
	}
}

func (u *projectionUses) bind(p *program, statement *stmt, s *scope) bool {
	e := statement.Expression
	if e.Type != "List[Int]" || (e.Op != "each" && e.Op != "list_comp") {
		return false
	}
	if *u == nil {
		reads := projectionUses{}
		for i := range p.Statements {
			st := &p.Statements[i]
			reads.scan(st.Expression, false)
			reads.scan(st.Requires, false)
			reads.scan(st.Ensures, false)
		}
		*u = reads
	}
	if (*u)[statement.Name] {
		if column := projectIntegers(e, s); column != nil {
			s.values[statement.Name] = column
			return true
		}
	}
	return false
}

type projectionTotals struct {
	count int
	sum   big.Int
}

// Limit speculation to a bound list, a pure predicate, and a single
// projection. On any shape mismatch the ordinary evaluator starts at
// the beginning without replaying effects or changing diagnostics.
func projectIntegers(e *expr, s *scope) *projectionTotals {
	if e.Type != "List[Int]" || len(e.Operands) < 2 || len(e.Operands) > 3 {
		return nil
	}
	var binder string
	switch e.Op {
	case "each":
		spec, _ := e.Value.(map[string]any)
		names, _ := spec["binders"].([]any)
		if spec["shape"] != "list" || len(names) != 1 {
			return nil
		}
		binder, _ = names[0].(string)
	case "list_comp":
		binder, _ = e.Value.(string)
	default:
		return nil
	}
	source, body := e.Operands[0], e.Operands[1]
	if binder == "" || source.Op != "name" || body.Type != "Int" {
		return nil
	}
	name, ok := source.Value.(string)
	if !ok {
		return nil
	}
	raw, _ := s.lookup(name)
	rows, ok := listItems(raw)
	if !ok {
		return nil
	}
	var predicate rowPredicate
	if len(e.Operands) == 3 {
		predicate = buildRowPredicate(e.Operands[2], binder, 4)
		if predicate == nil {
			return nil
		}
	}
	field := planRowField(body, binder)
	var constant *big.Int
	if !field.valid {
		n, ok := body.Value.(json.Number)
		if body.Op != "literal" || !ok || len(n) > 256 {
			return nil
		}
		constant, ok = new(big.Int).SetString(string(n), 10)
		if !ok {
			return nil
		}
	}
	result := new(projectionTotals)
	for _, row := range rows {
		if predicate != nil {
			pass, ok := predicate(row)
			if !ok {
				return nil
			}
			if !pass {
				continue
			}
		}
		result.count++
		if field.valid {
			item, found := field.read(row)
			n, ok := item.(*big.Int)
			if !found || !ok || n == nil {
				return nil
			}
			result.sum.Add(&result.sum, n)
		}
	}
	if constant != nil {
		result.sum.SetInt64(int64(result.count))
		result.sum.Mul(&result.sum, constant)
	}
	return result
}
