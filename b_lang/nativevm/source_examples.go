package main

import (
	"encoding/json"
	"fmt"
	"math/big"
	"slices"
	"sort"
)

type precedent struct {
	target          string
	added, existing []*expr
}

// Use the same closed scalar fragment as the reference reader. Evaluating a
// checked fact must never run a top-level statement, read input or import a host.
type scalarFacts struct {
	checker        *checker
	budget         int
	numbers, texts map[string]any
	ordered        bool
}

func scalarFragment(t string) bool { return t == "Int" || t == "Text" || t == "Bool" }

func (s *scalarFacts) closed(f *stmt, visiting map[string]bool) bool {
	if f == nil || !scalarFragment(f.Type) || f.Requires != nil || f.Ensures != nil || visiting[f.Name] {
		return false
	}
	for _, p := range f.Parameters {
		if !scalarFragment(p.Type) {
			return false
		}
	}
	visiting[f.Name] = true
	defer delete(visiting, f.Name)
	var inspect func(*expr) bool
	inspect = func(e *expr) bool {
		s.budget--
		if s.budget < 0 || !scalarFragment(e.Type) {
			return false
		}
		args := e.Operands
		switch e.Op {
		case "literal":
			switch v := e.Value.(type) {
			case json.Number:
				s.numbers[v.String()] = v
			case string:
				s.texts[v] = v
			}
		case "name":
			return slices.ContainsFunc(f.Parameters, func(p field) bool { return p.Name == e.Value && p.Type == e.Type })
		case "call":
			if args[0].Op != "name" || !s.closed(s.checker.funcs[args[0].Value.(string)], visiting) {
				return false
			}
			args = args[1:]
		case "guard":
			if args[0].Type != e.Type {
				return false
			}
		case "cmp":
			if args[0].Type != args[1].Type {
				return false
			}
			if args[0].Type == "Int" && e.Value != "==" && e.Value != "!=" {
				s.ordered = true
			}
		case "add", "sub", "mul", "neg", "mod":
			if e.Type != "Int" {
				return false
			}
			s.ordered = true
		case "conditional", "or", "and", "not":
		default:
			return false
		}
		for _, arg := range args {
			if !inspect(arg) {
				return false
			}
		}
		return true
	}
	return inspect(f.Expression)
}

func (s *scalarFacts) known(name string, args []any, body *expr) (value any, known bool) {
	f := s.checker.funcs[name]
	if f == nil || len(args) != len(f.Parameters) {
		return nil, false
	}
	// The runtime work limit applies only to the isolated comparison machine.
	m := s.checker.proofMachine()
	work := 200000
	m.work = &work
	m.global = (&scope{}).child()
	for name, fn := range s.checker.funcs {
		m.global.values[name] = fn
	}
	original := *f
	if body != nil {
		original.Expression = body
	}
	s.budget = 4096
	if !s.closed(&original, map[string]bool{}) {
		return nil, false
	}
	defer func() {
		if recover() != nil {
			value = nil
			known = false
		}
	}()
	for i, a := range args {
		if scalarType(a) != f.Parameters[i].Type {
			return nil, false
		}
		args[i] = m.eval(literal(a), m.global)
	}
	value = m.call(&original, args)
	return value, true
}

func factArgs(es []*expr, params []field) []any {
	if len(es) != len(params) {
		fail("E_ARITY: precedent expects %d arguments", len(params))
	}
	values := make([]any, len(es))
	for i, e := range es {
		v, ok := scalarValue(e)
		if !ok || scalarType(v) != params[i].Type {
			fail("E_TYPE: precedent requires a %s literal", params[i].Type)
		}
		values[i] = v
	}
	return values
}
func mentions(e *expr, names map[string]bool) bool {
	if e.Op == "name" && names[e.Value.(string)] {
		return true
	}
	for _, v := range e.Operands {
		if mentions(v, names) {
			return true
		}
	}
	return false
}

func (s *scalarFacts) representatives(t string, count int) []any {
	if t == "Bool" {
		return []any{false, true}
	}
	values := []any{}
	switch t {
	case "Int":
		for _, v := range s.numbers {
			values = append(values, v)
		}
		if s.ordered {
			for _, v := range slices.Clone(values) {
				for _, off := range []int{-1, 1} {
					values = append(values, json.Number(new(big.Int).Add(intValue(v), integer(off)).String()))
				}
			}
			for i := -2; i <= 2; i++ {
				values = append(values, json.Number(fmt.Sprint(i)))
			}
			values = orderedUnique(values)
			sort.SliceStable(values, func(i, j int) bool {
				return new(big.Int).Abs(intValue(values[i])).Cmp(new(big.Int).Abs(intValue(values[j]))) < 0
			})
			return values
		}
	case "Text":
		for _, v := range s.texts {
			values = append(values, v)
		}
	default:
		return nil
	}
	values = orderedUnique(values)
	for i := 0; count > 0; i++ {
		var fresh any = json.Number(fmt.Sprint(i))
		if t == "Text" {
			fresh = fmt.Sprintf("_other_%d", i)
		}
		if !slices.Contains(values, fresh) {
			values = append(values, fresh)
			count--
		}
	}
	return values
}

func (s *scalarFacts) like(row precedent) {
	c := s.checker
	rule := c.funcs[row.target]
	newArgs, oldArgs := factArgs(row.added, rule.Parameters), factArgs(row.existing, rule.Parameters)
	if slices.Equal(newArgs, oldArgs) {
		fail("E_LIKE: a case cannot be its own precedent")
	}
	// also wraps the original body in one outer conditional for all additions.
	prior, known := s.known(rule.Name, slices.Clone(oldArgs), rule.Expression.Operands[2])
	if !known || prior != true {
		fail("E_LIKE: %s must already cover the precedent", rule.Name)
	}
	byName := map[string]int{}
	for i, p := range rule.Parameters {
		byName[p.Name] = i
	}
	for _, name := range sortedModuleNames(c.funcs) {
		f := c.funcs[name]
		if f.Name == rule.Name || !c.parser.pure[name] {
			continue
		}
		varying := map[string]bool{}
		extras := map[string]int{}
		sharedTypes := true
		for _, p := range f.Parameters {
			if i, ok := byName[p.Name]; ok {
				if p.Type != rule.Parameters[i].Type {
					sharedTypes = false
				}
				if oldArgs[i] != newArgs[i] {
					varying[p.Name] = true
				}
			} else {
				extras[p.Type]++
			}
		}
		if !sharedTypes || len(varying) == 0 || !mentions(f.Expression, varying) {
			continue
		}
		left, right := make([]any, len(f.Parameters)), make([]any, len(f.Parameters))
		tries := 0
		var test func(int)
		test = func(i int) {
			if tries >= 64 {
				return
			}
			if i == len(f.Parameters) {
				tries++
				a, okA := s.known(name, slices.Clone(left), nil)
				b, okB := s.known(name, slices.Clone(right), nil)
				if okA && okB && !equal(a, b) {
					fail("E_LIKE: %s gives different results for the new and existing cases", name)
				}
				return
			}
			p := f.Parameters[i]
			if j, ok := byName[p.Name]; ok {
				left[i], right[i] = newArgs[j], oldArgs[j]
				test(i + 1)
				return
			}
			for _, v := range s.representatives(p.Type, extras[p.Type]) {
				left[i], right[i] = v, v
				test(i + 1)
				if tries >= 64 {
					return
				}
			}
		}
		test(0)
	}
}

func (c *checker) checkFacts() {
	if len(c.parser.facts) == 0 && len(c.parser.precedents) == 0 {
		return
	}
	s := scalarFacts{checker: c, numbers: map[string]any{}, texts: map[string]any{}}
	for _, name := range sortedModuleNames(c.parser.facts) {
		for _, r := range c.parser.facts[name] {
			actual, ok := s.known(name, slices.Clone(r.args), nil)
			if ok && (valueKind(actual) != scalarType(r.value) || !equal(actual, c.proofMachine().eval(literal(r.value), nil))) {
				fail("E_EXAMPLE: %s%s expected %v, got %s", name, r.key, r.value, render(actual, "print"))
			}
		}
	}
	if len(c.parser.precedents) > 0 {
		for _, name := range sortedModuleNames(c.funcs) {
			s.budget = 4096
			s.closed(c.funcs[name], map[string]bool{})
		}
		for _, p := range c.parser.precedents {
			s.like(p)
		}
	}
}

func valueKind(v any) string {
	switch v.(type) {
	case *big.Int:
		return "Int"
	case float64:
		return "Float"
	case bool:
		return "Bool"
	case string:
		return "Text"
	default:
		return "None"
	}
}
