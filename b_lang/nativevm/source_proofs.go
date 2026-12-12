package main

import (
	"math/big"
	"slices"
	"strings"
)

// Only fold expressions composed of known scalar operations. Build checks never
// read standard input or execute a user function to discover its result.
func constantValue(e *expr, known map[string]any, m *machine) (value any, ok bool) {
	if e == nil {
		return nil, false
	}
	if e.Op == "guard" && (strings.HasPrefix(e.Type, "List[") || strings.HasPrefix(e.Type, "Dict[")) {
		return nil, false
	}
	switch e.Op {
	case "name":
		v, found := known[e.Value.(string)]
		return v, found
	case "core", "builtin":
		name, _ := e.Value.(string)
		if !m.preview || !colorWord(name) {
			return nil, false
		}
	case "literal":
		return m.eval(e, (&scope{}).child()), true
	case "guard", "neg", "not", "cmp", "add", "sub", "mul", "div", "mod", "list", "dict", "conditional", "and", "or", "coalesce", "contains", "example":
	default:
		return nil, false
	}
	local := (&scope{}).child()
	var args []*expr
	for i, x := range e.Operands {
		if i == 1 && e.Op == "and" && local.values["0"] == false {
			return false, true
		}
		if i == 1 && e.Op == "or" && local.values["0"] == true {
			return true, true
		}
		if i == 1 && e.Op == "coalesce" && local.values["0"] != nil {
			return local.values["0"], true
		}
		if i == 1 && e.Op == "conditional" {
			if local.values["0"] == true {
				return constantValue(e.Operands[1], known, m)
			}
			return constantValue(e.Operands[2], known, m)
		}
		v, yes := constantValue(x, known, m)
		if !yes {
			return nil, false
		}
		key := string(rune('0' + i))
		local.values[key] = v
		args = append(args, expression("name", key))
	}
	node := *e
	node.Operands = args
	return m.eval(&node, local), true
}
func contractNames(e *expr, allowed map[string]bool) {
	if e == nil {
		return
	}
	switch e.Op {
	case "name":
		if !allowed[e.Value.(string)] {
			fail("E_CONTRACT: invalid reference %s", e.Value)
		}
	case "literal", "guard", "neg", "not", "and", "or", "cmp", "add", "sub", "mul", "div", "mod":
	default:
		fail("E_CONTRACT: invalid contract operation %s", e.Op)
	}
	for _, x := range e.Operands {
		contractNames(x, allowed)
	}
}

type intRange struct{ low, high *big.Int }

func larger(a, b *big.Int) *big.Int {
	if a == nil || b.Cmp(a) > 0 {
		return b
	}
	return a
}
func smaller(a, b *big.Int) *big.Int {
	if a == nil || b.Cmp(a) < 0 {
		return b
	}
	return a
}
func intLiteral(e *expr) *big.Int {
	if e.Op == "guard" || e.Op == "neg" {
		n := intLiteral(e.Operands[0])
		if n != nil && e.Op == "neg" {
			return new(big.Int).Neg(n)
		}
		return n
	}
	if e.Op != "literal" {
		return nil
	}
	v, ok := scalarValue(e)
	if !ok || scalarType(v) != "Int" {
		return nil
	}
	return intValue(v)
}
func limits(e *expr, rs map[string]intRange) {
	if e == nil {
		return
	}
	if e.Op == "and" {
		limits(e.Operands[0], rs)
		limits(e.Operands[1], rs)
		return
	}
	if e.Op != "cmp" {
		return
	}
	a, b := e.Operands[0], e.Operands[1]
	op := e.Value.(string)
	if a.Op != "name" {
		a, b = b, a
		op = map[string]string{">": "<", "<": ">", "<=": ">=", ">=": "<=", "==": "=="}[op]
	}
	if a.Op != "name" || a.Type != "Int" {
		return
	}
	v := intLiteral(b)
	if v == nil {
		return
	}
	k := a.Value.(string)
	r := rs[k]
	switch op {
	case ">":
		v.Add(v, big.NewInt(1))
		r.low = larger(r.low, v)
	case ">=":
		r.low = larger(r.low, v)
	case "<":
		v.Sub(v, big.NewInt(1))
		r.high = smaller(r.high, v)
	case "<=":
		r.high = smaller(r.high, v)
	case "==":
		r.low = larger(r.low, v)
		r.high = smaller(r.high, v)
	}
	if r.low != nil && r.high != nil && r.low.Cmp(r.high) > 0 {
		fail("E_PRECONDITION_EMPTY: contradictory bounds for %s", k)
	}
	rs[k] = r
}
func interval(e *expr, r map[string]intRange) intRange {
	if n := intLiteral(e); n != nil {
		return intRange{n, n}
	}
	if e.Op == "name" {
		return r[e.Value.(string)]
	}
	if e.Op == "guard" {
		return interval(e.Operands[0], r)
	}
	if e.Op != "add" && e.Op != "sub" {
		return intRange{}
	}
	a, b := interval(e.Operands[0], r), interval(e.Operands[1], r)
	var out intRange
	if e.Op == "add" {
		if a.low != nil && b.low != nil {
			out.low = new(big.Int).Add(a.low, b.low)
		}
		if a.high != nil && b.high != nil {
			out.high = new(big.Int).Add(a.high, b.high)
		}
	} else {
		if a.low != nil && b.high != nil {
			out.low = new(big.Int).Sub(a.low, b.high)
		}
		if a.high != nil && b.low != nil {
			out.high = new(big.Int).Sub(a.high, b.low)
		}
	}
	return out
}
func impossible(e *expr, r map[string]intRange) bool {
	if e == nil {
		return false
	}
	if e.Op == "and" {
		return impossible(e.Operands[0], r) || impossible(e.Operands[1], r)
	}
	if e.Op == "or" {
		return impossible(e.Operands[0], r) && impossible(e.Operands[1], r)
	}
	if e.Op != "cmp" {
		return false
	}
	a, b := interval(e.Operands[0], r), interval(e.Operands[1], r)
	op := e.Value.(string)
	if op == ">" || op == ">=" {
		a, b = b, a
		if op == ">" {
			op = "<"
		} else {
			op = "<="
		}
	}
	if a.low != nil && b.high != nil {
		n := a.low.Cmp(b.high)
		if op == "<" && n >= 0 || op == "<=" && n > 0 || op == "==" && n > 0 {
			return true
		}
	}
	return op == "==" && a.high != nil && b.low != nil && a.high.Cmp(b.low) < 0
}
func (c *checker) proofMachine() *machine {
	return &machine{rules: c.program.Rules, records: c.records, preview: c.program.Edition == "0.39-preview"}
}
func (c *checker) verifyContracts(f *stmt) {
	allowed := map[string]bool{}
	for _, p := range f.Parameters {
		allowed[p.Name] = true
	}
	if allowed["result"] && f.Ensures != nil {
		fail("E_CONTRACT: result is reserved in ensures")
	}
	contractNames(f.Requires, allowed)
	allowed["result"] = true
	contractNames(f.Ensures, allowed)
	m := c.proofMachine()
	if v, known := constantValue(f.Requires, nil, m); known && v == false {
		fail("E_PRECONDITION_EMPTY: %s requires false", f.Name)
	}
	r := map[string]intRange{}
	limits(f.Requires, r)
	r["result"] = interval(f.Expression, r)
	if v, known := constantValue(f.Ensures, nil, m); known && v == false || impossible(f.Ensures, r) {
		fail("E_POSTCONDITION: %s necessarily violates ensures", f.Name)
	}
}
func (c *checker) verifyCall(f *stmt, args []*expr) {
	if f.Expression != nil && f.Expression.Op == "native_cabi_v1" {
		c.verifyNativeIntegerArguments(f, args)
	}
	if f.Requires == nil {
		return
	}
	facts := map[string]any{}
	for i, a := range args {
		if v, known := constantValue(a, c.constants, c.proofMachine()); known {
			facts[f.Parameters[i].Name] = v
		}
	}
	if v, known := constantValue(f.Requires, facts, c.proofMachine()); known && v == false {
		fail("E_PRECONDITION: call violates requires of %s", f.Name)
	}
}
func (c *checker) narrowed(env types, cond *expr, truth bool) types {
	// In the preview a condition establishes a fact about a name, not a
	// sequence of progressively stronger facts each time that name recurs.
	var incoming types
	if c.parser.edition == "0.39-preview" {
		incoming = env
	}
	return narrowCondition(env, incoming, cond, truth)
}

func narrowCondition(env, incoming types, cond *expr, truth bool) types {
	if cond.Op == "not" {
		return narrowCondition(env, incoming, cond.Operands[0], !truth)
	}
	if cond.Op == "and" && truth || cond.Op == "or" && !truth {
		left := narrowCondition(env, incoming, cond.Operands[0], truth)
		return narrowCondition(left, incoming, cond.Operands[1], truth)
	}
	if cond.Op != "cmp" || !slices.Contains([]string{"==", "!="}, cond.Value.(string)) {
		return env
	}
	for i := 0; i < 2; i++ {
		x, y := cond.Operands[i], cond.Operands[1-i]
		if x.Op == "name" && y.Op == "literal" && y.Value == nil {
			n := x.Value.(string)
			t := env[n]
			if incoming != nil {
				t = incoming[n]
			}
			base, args := descriptor(t)
			if base == "Option" && ((cond.Value == "!=") == truth) {
				if env[n] == args[0] {
					return env
				}
				e := env.local()
				e[n] = args[0]
				return e
			}
		}
	}
	return env
}

func (c *checker) checkAddedContracts(f *stmt) {
	for _, args := range c.parser.guarded[f.Name] {
		known := map[string]any{}
		for i, a := range args {
			value, _ := scalarValue(a)
			if scalarType(value) != f.Parameters[i].Type {
				fail("E_ALSO: %s requires an exact %s literal", f.Name, f.Parameters[i].Type)
			}
			known[f.Parameters[i].Name], _ = constantValue(a, nil, c.proofMachine())
		}
		for i, condition := range []*expr{f.Requires, f.Ensures} {
			if i == 1 {
				known["result"] = true
			}
			if condition != nil {
				if v, ok := constantValue(condition, known, c.proofMachine()); !ok || v != true {
					fail("E_ALSO: the new case violates the contract of %s", f.Name)
				}
			}
		}
	}
}

func (c *checker) checkRecordCycles() {
	visited, active := map[string]bool{}, map[string]bool{}
	var visit func(string)
	visit = func(t string) {
		if active[t] {
			fail("E_TYPE: record %s contains itself", t)
		}
		if visited[t] {
			return
		}
		active[t] = true
		if fs, ok := c.records[t]; ok {
			for _, f := range fs {
				visit(f.Type)
			}
		} else {
			_, args := descriptor(t)
			for _, a := range args {
				visit(a)
			}
		}
		delete(active, t)
		visited[t] = true
	}
	for _, name := range sortedModuleNames(c.records) {
		visit(name)
	}
}

func (c *checker) checkKeeping() {
	definitions := map[string]*stmt{}
	for i := range c.program.Statements {
		s := &c.program.Statements[i]
		if s.Op == "fn" || s.Op == "let" {
			definitions[s.Name] = s
		}
	}
	for target, names := range c.parser.keeping {
		seen := map[string]bool{}
		var visit func(string)
		visit = func(name string) {
			if name == target {
				fail("E_KEEPING: protected function depends on %s", target)
			}
			if seen[name] {
				return
			}
			seen[name] = true
			f := definitions[name]
			if f == nil || f.Op == "fn" && !c.parser.pure[name] {
				fail("E_KEEPING: cannot establish independence through %s", name)
			}
			locals := types{}
			for _, p := range f.Parameters {
				locals[p.Name] = p.Type
			}
			var walk func(*expr, types)
			walk = func(e *expr, env types) {
				if e == nil {
					return
				}
				switch e.Op {
				case "name":
					n := e.Value.(string)
					if env[n] == "" {
						visit(n)
					}
				case "bind":
					walk(e.Operands[0], env)
					next := env.local()
					next[e.Value.(string)] = e.Operands[0].Type
					walk(e.Operands[1], next)
					return
				case "core":
					if !slices.Contains([]string{"scalar", "abs", "min", "max", "round_even", "round_even_preview", "round_away", "round_away_preview", "to_float", "to_float_preview", "to_int", "div_euclid", "rem_euclid", "rem_trunc", "str_contains", "str_starts", "str_ends", "str_lower", "str_upper", "str_trim"}, e.Value.(string)) {
						fail("E_KEEPING: unsupported operation %s", e.Value)
					}
				case "call":
					if e.Operands[0].Type != "Function" {
						fail("E_KEEPING: indirect call in %s", name)
					}
				case "literal", "guard", "cmp", "conditional", "not", "and", "or", "neg", "add", "sub", "mul", "div", "mod":
				default:
					fail("E_KEEPING: unsupported operation %s", e.Op)
				}
				for _, child := range e.Operands {
					walk(child, env)
				}
			}
			walk(f.Expression, locals)
			walk(f.Requires, locals)
			locals["result"] = f.Type
			walk(f.Ensures, locals)
		}
		for _, name := range names {
			if f := definitions[name]; f == nil || f.Op != "fn" {
				fail("E_KEEPING: unknown protected function %s", name)
			}
			visit(name)
		}
	}
}
