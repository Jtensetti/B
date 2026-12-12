package main

import (
	_ "embed"
	"encoding/json"
	"math/big"
	"sort"
	"strconv"
	"strings"
)

//go:embed source-units.json
var unitData []byte

type dimension map[string]int
type sourceUnit struct {
	factor, offset *big.Rat
	dim            dimension
}

func rat(s string) *big.Rat {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		fail("E_UNIT: bad factor %s", s)
	}
	return r
}
func dimensions(a, b dimension, sign int) dimension {
	c := dimension{}
	for k, v := range a {
		c[k] = v
	}
	for k, v := range b {
		c[k] += sign * v
		if c[k] == 0 {
			delete(c, k)
		}
	}
	return c
}
func dimName(d dimension) string {
	var keys []string
	for k := range d {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	var ds []string
	for _, k := range keys {
		ds = append(ds, k+"^"+strconv.Itoa(d[k]))
	}
	if len(ds) == 0 {
		return "Float"
	}
	return "Float[" + strings.Join(ds, "*") + "]"
}
func fromDimName(t string) dimension {
	d := dimension{}
	if !strings.HasPrefix(t, "Float[") || !strings.Contains(t, "^") {
		return d
	}
	for _, q := range strings.Split(t[6:len(t)-1], "*") {
		k, v, _ := strings.Cut(q, "^")
		d[k], _ = strconv.Atoi(v)
	}
	return d
}
func sourceUnits() (map[string]sourceUnit, map[string]string, map[string]bool) {
	var data struct {
		Units      map[string][]json.RawMessage
		Types      map[string]dimension
		Currencies []string
	}
	if err := json.Unmarshal(unitData, &data); err != nil {
		panic(err)
	}
	units := map[string]sourceUnit{}
	types := map[string]string{}
	for k, row := range data.Units {
		var f, o string
		var d dimension
		json.Unmarshal(row[0], &f)
		json.Unmarshal(row[1], &d)
		json.Unmarshal(row[2], &o)
		units[k] = sourceUnit{rat(f), rat(o), d}
	}
	for k, d := range data.Types {
		types[k] = dimName(d)
	}
	currencies := map[string]bool{}
	for _, name := range data.Currencies {
		currencies[name] = true
	}
	return units, types, currencies
}
func (p *sourceParser) declareUnit(kind string) {
	n := p.id()
	delete(p.moduleUnits, n)
	p.tagged[n] = true
	if p.accept("=") {
		factor := rat(p.pop())
		base := p.id()
		u, ok := p.units[base]
		if !ok {
			p.problem("unknown unit %s", base)
		}
		if p.edition == "0.39-preview" && factor.Sign() <= 0 {
			fail("E_UNIT: scale factor for %s must be positive", n)
		}
		f := new(big.Rat).Mul(factor, u.factor)
		if old, exists := p.units[n]; exists && !legacyUnits(p.edition) && (old.factor.Cmp(f) != 0 || dimName(old.dim) != dimName(u.dim)) {
			fail("E_UNIT: cannot redefine %s", n)
		}
		p.units[n] = sourceUnit{f, u.offset, u.dim}
		return
	}
	for {
		if _, known := p.units[n]; !known {
			p.units[n] = sourceUnit{rat("1"), rat("0"), dimension{n: 1}}
		}
		if !p.accept(",") {
			break
		}
		n = p.id()
		delete(p.moduleUnits, n)
		p.tagged[n] = true
	}
}
func legacyUnits(edition string) bool {
	// The 0.20.1 branch has freely declared tags and predates built-in SI quantities.
	rules := sourceProfiles()[edition]
	return rules["unit_scale_stmt"] && !rules["quantity"]
}
func (p *sourceParser) measure(spec string) sourceUnit {
	a, b, per := strings.Cut(spec, " per ")
	u, ok := p.units[a]
	if !ok {
		fail("E_UNIT: unknown unit %s", a)
	}
	if per {
		v, ok := p.units[b]
		if !ok || u.dim["Tabs"] != 0 || v.dim["Tabs"] != 0 {
			fail("E_UNIT: invalid ratio %s", spec)
		}
		return sourceUnit{new(big.Rat).Quo(u.factor, v.factor), rat("0"), dimensions(u.dim, v.dim, -1)}
	}
	return u
}
func floatNode(n *big.Rat) *expr {
	f, _ := n.Float64()
	s := strconv.FormatFloat(f, 'g', -1, 64)
	if !strings.ContainsAny(s, ".eE") {
		s += ".0"
	}
	return &expr{Op: "literal", Type: "Float", Value: json.Number(s), exact: new(big.Rat).Set(n)}
}
func scaleExpr(e *expr, u sourceUnit, inverse bool) *expr {
	if r := literalFraction(e); r != nil {
		if inverse {
			r.Sub(r, u.offset)
			r.Quo(r, u.factor)
		} else {
			r.Mul(r, u.factor)
			r.Add(r, u.offset)
		}
		return floatNode(r)
	}
	if inverse {
		if u.offset.Sign() != 0 {
			e = expression("sub", nil, e, floatNode(u.offset))
		}
		e = expression("div", nil, e, floatNode(u.factor))
	} else {
		e = expression("mul", nil, e, floatNode(u.factor))
		if u.offset.Sign() != 0 {
			e = expression("add", nil, e, floatNode(u.offset))
		}
	}
	e.Type = "Float"
	return e
}

func literalFraction(e *expr) *big.Rat {
	if e.exact != nil {
		return new(big.Rat).Set(e.exact)
	}
	if n, ok := e.Value.(json.Number); ok && e.Op == "literal" {
		return rat(n.String())
	}
	return nil
}

func zeroQuantity(e *expr, target string) bool {
	if !strings.Contains(target, "^") || e.Op != "literal" || (e.Type != "Int" && e.Type != "Float") {
		return false
	}
	n := literalFraction(e)
	return n != nil && n.Sign() == 0
}

func foldQuantity(e *expr) *expr {
	a, b := e.Operands[0], e.Operands[1]
	if len(fromDimName(a.Type)) == 0 && len(fromDimName(b.Type)) == 0 {
		return e
	}
	x, y := literalFraction(a), literalFraction(b)
	if x == nil || y == nil {
		return e
	}
	switch e.Op {
	case "add":
		x.Add(x, y)
	case "sub":
		x.Sub(x, y)
	case "mul":
		x.Mul(x, y)
	case "div":
		if y.Sign() == 0 {
			return e
		}
		x.Quo(x, y)
	default:
		return e
	}
	v := floatNode(x)
	v.Type = e.Type
	return v
}
