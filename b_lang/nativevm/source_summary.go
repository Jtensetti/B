package main

import (
	"encoding/json"
	"strings"
)

func (p *sourceParser) summary() *expr {
	binder := p.bindingName()
	p.need("in")
	source := p.parse(0)
	p.need("{")
	p.nl()
	var fields [][]any
	operands := []*expr{source}
	for !p.accept("}") {
		key := p.id()
		p.need(":")
		op := p.id()
		var value, guard, def any
		switch op {
		case "sum", "min", "max":
			value = len(operands)
			operands = append(operands, p.parse(0))
		case "count":
		default:
			p.problem("unknown reduction %s", op)
		}
		if p.accept("where") {
			p.nl()
			guard = len(operands)
			operands = append(operands, p.parse(0))
		}
		if op == "min" || op == "max" {
			p.need("default")
			s := ""
			if p.accept("-") {
				s = "-"
			} else {
				p.accept("+")
			}
			n := p.pop()
			if !decimalLiteral.MatchString(n) {
				p.problem("expected numeric default")
			}
			def = json.Number(s + n)
		}
		fields = append(fields, []any{key, op, value, guard, def})
		if p.peek() != "}" && p.peek() != "\n" && !p.accept(";") {
			p.problem("expected summary row separator")
		}
		p.nl()
	}
	return expression("summarize", map[string]any{"binder": binder, "fields": fields}, operands...)
}
func (c *checker) checkSummary(e *expr, env types, hint string) *expr {
	d := e.Value.(map[string]any)
	k := e.Operands
	k[0] = c.check(k[0], env, "")
	base, args := descriptor(k[0].Type)
	if base != "List" {
		fail("E_TYPE: summarize needs a list")
	}
	local := env.local()
	child := c.withLocalScope()
	binder := d["binder"].(string)
	c.checkPreviewBinder("summarize", binder, local)
	local[binder] = args[0]
	var fields []field
	seen := map[string]bool{}
	previewFlow := sourceProfiles()[c.parser.edition]["flow_summary_guards"]
	for _, row := range d["fields"].([][]any) {
		key := row[0].(string)
		if seen[key] {
			fail("E_TYPE: duplicate summary field %s", key)
		}
		seen[key] = true
		t := "Int"
		guard, hasGuard := row[3].(int)
		valueScope := local
		if previewFlow && hasGuard {
			k[guard] = guardAs(child.check(k[guard], local, "Bool"), "Bool")
			// A reducer only evaluates its own value after its filter passes.
			valueScope = child.narrowed(local, k[guard], true)
		}
		if i, ok := row[2].(int); ok {
			k[i] = child.check(k[i], valueScope, "")
			if previewFlow && k[i].Type == "Any" {
				// Check dynamic payloads only after this reducer's own filter passes.
				k[i] = guardAs(k[i], "Int")
			}
			t = k[i].Type
			if !isNumericType(t) && t != "Any" {
				fail("E_TYPE: numeric reduction expects a number")
			}
			if fallback, ok := row[4].(json.Number); previewFlow && ok {
				// A min/max default has the same numeric type as a selected
				// value, including when a filter leaves no matching rows.
				base, _ := descriptor(t)
				floatDefault := strings.ContainsAny(string(fallback), ".eE")
				if base == "Int" && floatDefault {
					fail("E_TYPE: summarize %s default: expected Int, got Float", key)
				}
				if base == "Float" && !floatDefault {
					row[4] = json.Number(floatText(num(number(fallback))))
				}
			}
		}
		if !previewFlow && hasGuard {
			k[guard] = child.check(k[guard], local, "Bool")
			expectType("Bool", k[guard].Type)
		}
		fields = append(fields, field{key, t})
	}
	if c.summaryFields != nil && len(fields) > 0 {
		same := true
		for _, f := range fields[1:] {
			if f.Type != fields[0].Type {
				same = false
				break
			}
		}
		if same {
			e.Type = "Dict[Text, " + fields[0].Type + "]"
			c.summaryFields[e] = fields
			return e
		}
	}
	e.Type = c.shape(fields)
	if strings.HasPrefix(hint, "Dict[") {
		for _, f := range fields {
			expectType(itemType(hint), f.Type)
		}
		e.Type = hint
	}
	return e
}
