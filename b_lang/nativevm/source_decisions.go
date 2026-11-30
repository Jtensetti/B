package main

import (
	"encoding/json"
	"fmt"
	"math/big"
	"slices"
	"sort"
	"strings"
)

type sourceGroup struct {
	domain string
	values []any
}
type sourcePending struct {
	name        string
	cond, value *expr
}
type sourceFact struct {
	args  []any
	value any
	key   string
}

func knowledge() map[string]string {
	var d struct{ Knowledge map[string]string }
	if err := json.Unmarshal(unitData, &d); err != nil {
		panic(err)
	}
	return d.Knowledge
}
func scalarValue(e *expr) (any, bool) {
	if e.Op == "literal" {
		return e.Value, true
	}
	if e.Op == "neg" && len(e.Operands) == 1 {
		if n, ok := e.Operands[0].Value.(json.Number); ok {
			return json.Number("-" + string(n)), true
		}
	}
	return nil, false
}
func validateMembers(name string, vs, domain []any) {
	seen := map[string]bool{}
	for _, v := range vs {
		key := factKey(v)
		if seen[key] || scalarType(v) != scalarType(vs[0]) || !slices.Contains([]string{"Bool", "Int", "Text"}, scalarType(v)) {
			fail("E_DOMAIN: invalid or duplicate value in %s", name)
		}
		seen[key] = true
		if domain != nil {
			found := false
			for _, k := range domain {
				if factKey(k) == key {
					found = true
				}
			}
			if !found {
				fail("E_DOMAIN: %s is outside %s", key, name)
			}
		}
	}
}
func (p *sourceParser) factValue() any {
	e := p.atom()
	v, ok := scalarValue(e)
	if !ok {
		p.problem("expected scalar literal")
	}
	return v
}
func factKey(v any) string {
	b, err := json.Marshal(v)
	if err != nil {
		panic(err)
	}
	return string(b)
}
func (p *sourceParser) addFact(name string, args []*expr, result, was *expr, approx bool) {
	var vs []any
	for _, e := range args {
		v, ok := scalarValue(e)
		if !ok {
			return
		}
		vs = append(vs, v)
	}
	v, ok := scalarValue(result)
	if !ok || approx {
		return
	}
	key := factKey(vs)
	rows := p.facts[name]
	for i, r := range rows {
		if r.key != key {
			continue
		}
		if was != nil {
			old, valid := scalarValue(was)
			if !valid || factKey(old) != factKey(r.value) {
				fail("E_EXAMPLE: stale previous result for %s%s", name, key)
			}
		} else if factKey(r.value) != factKey(v) {
			fail("E_EXAMPLE: contradictory results for %s%s", name, key)
		}
		rows[i].value = v
		p.facts[name] = rows
		return
	}
	if was != nil {
		fail("E_EXAMPLE: no previous result for %s%s", name, key)
	}
	p.facts[name] = append(rows, sourceFact{vs, v, key})
}
func (p *sourceParser) expandDecisions(pr *program) {
	hints := map[string][]any{}
	var walk func(*expr)
	walk = func(e *expr) {
		if e == nil {
			return
		}
		if e.Op == "cmp" {
			for i := 0; i < 2; i++ {
				x, y := e.Operands[i], e.Operands[1-i]
				if v, ok := scalarValue(y); ok && x.Op == "name" {
					n := x.Value.(string)
					hints[n] = append(hints[n], v)
				}
			}
		}
		for _, x := range e.Operands {
			walk(x)
		}
	}
	for _, s := range pr.Statements {
		walk(s.Expression)
		walk(s.Requires)
		walk(s.Ensures)
	}
	for name, values := range hints {
		if domain := p.domains[name]; domain != nil {
			for _, v := range values {
				if scalarType(v) == scalarType(domain[0]) {
					validateMembers(name, []any{v}, domain)
				}
			}
		}
	}
	for i := range pr.Statements {
		s := &pr.Statements[i]
		if s.Op == "example_check" {
			call := s.Expression.Operands[0]
			var vs []any
			all := true
			for _, a := range call.Operands[1:] {
				v, ok := scalarValue(a)
				if !ok {
					all = false
					break
				}
				vs = append(vs, v)
			}
			if all && len(s.Expression.Operands) == 2 {
				for _, r := range p.facts[s.Target] {
					if r.key == factKey(vs) {
						s.Expression.Operands[1] = literal(r.value)
						break
					}
				}
			}
			continue
		}
		if s.Op != "fn" {
			continue
		}
		if s.Expression.Op == "learn" {
			s.Expression = p.derive(s, hints)
		}
		if additions := p.additions[s.Name]; len(additions) > 0 {
			p.guarded[s.Name] = additions
			if s.Type != "Bool" {
				fail("E_ALSO: also requires a predicate returning Bool")
			}
			var anyCase *expr
			duplicates := map[string]bool{}
			for _, args := range additions {
				if len(args) != len(s.Parameters) {
					fail("E_ARITY: also %s", s.Name)
				}
				var cond *expr
				key := factKey(args)
				if duplicates[key] {
					fail("E_ALSO: duplicate case for %s", s.Name)
				}
				duplicates[key] = true
				for j, arg := range args {
					if _, ok := scalarValue(arg); !ok {
						fail("E_ALSO: expected scalar arguments")
					}
					a := expression("cmp", "==", expression("name", s.Parameters[j].Name), arg)
					cond = conjunction(cond, a, "and")
				}
				if cond == nil {
					cond = literal(true)
				}
				anyCase = conjunction(anyCase, cond, "or")
			}
			s.Expression = expression("conditional", nil, anyCase, literal(true), s.Expression)
			delete(p.additions, s.Name)
		}
	}
	for n := range p.additions {
		fail("E_ALSO: undefined %s", n)
	}
}
func conjunction(a, b *expr, op string) *expr {
	if a == nil {
		return b
	}
	return expression(op, nil, a, b)
}

type ruleAtom struct {
	index int
	op    string
	v     any
	g     string
}

func numericFact(v any) *big.Rat {
	n, ok := v.(json.Number)
	if !ok {
		return nil
	}
	return rat(n.String())
}
func factOrder(a, b any) int {
	if x := numericFact(a); x != nil {
		return x.Cmp(numericFact(b))
	}
	return strings.Compare(fmt.Sprint(a), fmt.Sprint(b))
}
func (a ruleAtom) holds(v any) bool {
	switch a.op {
	case "group":
		for _, x := range a.v.([]any) {
			if factKey(x) == factKey(v) {
				return true
			}
		}
		return false
	case "<":
		return factOrder(v, a.v) < 0
	case ">=":
		return factOrder(v, a.v) >= 0
	default:
		return factKey(v) == factKey(a.v)
	}
}
func (a ruleAtom) expression(f *stmt) *expr {
	x := expression("name", f.Parameters[a.index].Name)
	switch a.op {
	case "bool":
		if a.v == true {
			return x
		}
		return expression("not", nil, x)
	case "group":
		return expression("contains", nil, x, expression("name", a.g))
	default:
		return expression("cmp", a.op, x, literal(a.v))
	}
}
func orderedUnique(vs []any) []any {
	seen := map[string]bool{}
	var result []any
	for _, v := range vs {
		k := factKey(v)
		if !seen[k] {
			result = append(result, v)
			seen[k] = true
		}
	}
	sort.SliceStable(result, func(i, j int) bool { return factOrder(result[i], result[j]) < 0 })
	return result
}
func intValue(v any) *big.Int {
	n, ok := new(big.Int).SetString(string(v.(json.Number)), 10)
	if !ok {
		fail("E_EXAMPLE: expected an integer")
	}
	return n
}
func scalarType(v any) string {
	switch x := v.(type) {
	case bool:
		return "Bool"
	case string:
		return "Text"
	case json.Number:
		if strings.ContainsAny(string(x), ".eE") {
			return "Float"
		}
		return "Int"
	default:
		return "None"
	}
}
func (p *sourceParser) derive(f *stmt, hints map[string][]any) *expr {
	rows := p.facts[f.Name]
	if len(rows) == 0 {
		fail("E_EXAMPLE: %s needs examples", f.Name)
	}
	var outputs []any
	freq := map[string]int{}
	for _, r := range rows {
		if len(r.args) != len(f.Parameters) || scalarType(r.value) != f.Type {
			fail("E_EXAMPLE: invalid example for %s", f.Name)
		}
		for i, x := range r.args {
			if scalarType(x) != f.Parameters[i].Type {
				fail("E_TYPE: wrong example input for %s", f.Name)
			}
		}
		outputs = append(outputs, r.value)
		freq[factKey(r.value)]++
	}
	outputs = orderedUnique(outputs)
	groups := sortedModuleNames(p.groups)
	var axes [][]ruleAtom
	for i, param := range f.Parameters {
		var axis []ruleAtom
		var vs []any
		for _, r := range rows {
			vs = append(vs, r.args[i])
		}
		for _, v := range hints[param.Name] {
			if scalarType(v) == param.Type {
				vs = append(vs, v)
			}
		}
		vs = orderedUnique(vs)
		switch param.Type {
		case "Bool":
			axis = []ruleAtom{{i, "bool", true, ""}, {i, "bool", false, ""}}
		case "Text":
			for _, g := range groups {
				if p.groups[g].domain == param.Name {
					axis = append(axis, ruleAtom{i, "group", p.groups[g].values, g})
				}
			}
			if d := p.domains[param.Name]; len(d) > 0 {
				vs = d
			}
			for _, v := range vs {
				axis = append(axis, ruleAtom{i, "==", v, ""})
			}
		case "Int":
			var ts []any
			for j, v := range vs {
				n := intValue(v)
				ts = append(ts, v, json.Number(new(big.Int).Add(n, big.NewInt(1)).String()))
				if j > 0 {
					a := intValue(vs[j-1])
					if new(big.Int).Sub(n, a).Cmp(big.NewInt(1)) > 0 {
						m := new(big.Int).Add(n, a)
						m.Add(m, big.NewInt(1))
						m.Div(m, big.NewInt(2))
						ts = append(ts, json.Number(m.String()))
					}
				}
			}
			for _, t := range orderedUnique(ts) {
				axis = append(axis, ruleAtom{i, "<", t, ""}, ruleAtom{i, ">=", t, ""})
			}
			for _, v := range vs {
				axis = append(axis, ruleAtom{i, "==", v, ""})
			}
		default:
			fail("E_EXAMPLE: unsupported parameter %s", param.Type)
		}
		axes = append(axes, axis)
	}
	var tests [][]ruleAtom
	for _, axis := range axes {
		for _, a := range axis {
			tests = append(tests, []ruleAtom{a})
		}
	}
	for i, first := range axes {
		for _, second := range axes[i+1:] {
			for _, a := range first {
				for _, b := range second {
					tests = append(tests, []ruleAtom{a, b})
				}
			}
		}
	}
	for _, axis := range axes {
		for _, a := range axis {
			if a.op == ">=" {
				for _, b := range axis {
					if b.op == "<" && factOrder(a.v, b.v) < 0 {
						tests = append(tests, []ruleAtom{a, b})
					}
				}
			}
		}
	}
	type candidate struct {
		atoms []ruleAtom
		mask  *big.Int
	}
	var choices []candidate
	for _, test := range tests {
		mask := new(big.Int)
		for i, r := range rows {
			yes := true
			for _, a := range test {
				if !a.holds(r.args[a.index]) {
					yes = false
					break
				}
			}
			if yes {
				mask.SetBit(mask, i, 1)
			}
		}
		if mask.Sign() != 0 {
			choices = append(choices, candidate{test, mask})
		}
	}
	labels := map[string]*big.Int{}
	for _, out := range outputs {
		m := new(big.Int)
		for i, r := range rows {
			if factKey(r.value) == factKey(out) {
				m.SetBit(m, i, 1)
			}
		}
		labels[factKey(out)] = m
	}
	everything := new(big.Int).Sub(new(big.Int).Lsh(big.NewInt(1), uint(len(rows))), big.NewInt(1))
	type branch struct {
		candidate candidate
		output    any
	}
	var best []branch
	var fallback any
	score := -1
	work := 0
	var search func(*big.Int, int, []branch)
	search = func(rem *big.Int, budget int, path []branch) {
		work++
		if work > 400000 {
			fail("E_EXAMPLE: rule search limit for %s", f.Name)
		}
		if budget == 0 {
			for _, v := range outputs {
				k := factKey(v)
				if new(big.Int).AndNot(rem, labels[k]).Sign() == 0 && freq[k] > score {
					score = freq[k]
					fallback = v
					best = slices.Clone(path)
				}
			}
			return
		}
		if budget < 2 || len(path) >= 4 || rem.Sign() == 0 {
			return
		}
		for _, c := range choices {
			cost := 1 + len(c.atoms)
			if cost > budget {
				continue
			}
			covered := new(big.Int).And(rem, c.mask)
			if covered.Sign() == 0 {
				continue
			}
			for _, v := range outputs {
				if new(big.Int).AndNot(covered, labels[factKey(v)]).Sign() == 0 {
					search(new(big.Int).AndNot(rem, covered), budget-cost, append(path, branch{c, v}))
					break
				}
			}
		}
	}
	for b := 0; b <= 10 && score < 0; b++ {
		search(everything, b, nil)
	}
	if score < 0 {
		fail("E_EXAMPLE: cannot derive %s", f.Name)
	}
	body := literal(fallback)
	for i := len(best) - 1; i >= 0; i-- {
		var cond *expr
		for _, a := range best[i].candidate.atoms {
			cond = conjunction(cond, a.expression(f), "and")
		}
		body = expression("conditional", nil, cond, literal(best[i].output), body)
	}
	return body
}
