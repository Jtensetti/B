package main

import (
	"bytes"
	"encoding/json"
	"strings"
)

// Standalone programs normally use the compiler's compact BIR 2 field order.
// Avoid reflecting over every operand on each launch. All other encodings
// and diagnostics belong to the general reader. Both use the same validator.
func loadEmbeddedProgram(raw []byte) *program {
	p := decodeStandalone(raw)
	if p == nil {
		return loadProgram(raw)
	}
	checkProgram(p)
	return p
}

type birCursor struct {
	orderedJSONCursor
	nodes []expr
}

// Expressions stay alive together with their program. Allocate fixed blocks
// so that previously returned pointers stay valid without copying the tree.
func (c *birCursor) nextExpression() *expr {
	if len(c.nodes) == 0 {
		if len(c.rest) < 4096 {
			return new(expr)
		}
		// 63 128-byte nodes and the allocator header fit in 8 KiB on amd64.
		c.nodes = make([]expr, 63)
	}
	e := &c.nodes[0]
	c.nodes = c.nodes[1:]
	return e
}

func (c *birCursor) match(s string) bool {
	if !strings.HasPrefix(c.rest, s) {
		return false
	}
	c.rest = c.rest[len(s):]
	return true
}

// The cursor checks tokens and separators, but each metadata decoder starts
// at depth zero. Counting even quoted openers bounds the whole JSON depth.
// Keep the full preflight for possible depth overflow and large inputs so a
// malformed suffix cannot force construction of an arbitrarily large tree.
func needsBIRPreflight(raw []byte) bool {
	return len(raw) > 256<<10 || bytes.Count(raw, []byte{'{'})+bytes.Count(raw, []byte{'['}) > 10000
}

func decodeStandalone(raw []byte) *program {
	var c birCursor
	c.rest = string(raw)
	if !c.match(`{"schema":"bir","version":2,`) || needsBIRPreflight(raw) && !json.Valid(raw) {
		return nil
	}
	p := &program{Schema: "bir", Version: 2, Statements: []stmt{}}
	if c.match(`"execution_rules":1,`) {
		p.Rules = 1
	}
	if c.match(`"language_edition":`) && (!c.string(&p.Edition) || !c.take(',')) {
		return nil
	}
	if !c.match(`"statements":[`) {
		return nil
	}
	if !c.take(']') {
		for {
			p.Statements = append(p.Statements, stmt{})
			if !c.statement(&p.Statements[len(p.Statements)-1]) {
				return nil
			}
			if c.take(']') {
				break
			}
			if !c.take(',') {
				return nil
			}
		}
	}
	if c.match(`,"records":`) && !c.decode(&p.Records) ||
		c.match(`,"enums":`) && !c.decode(&p.Enums) ||
		!c.take('}') || !c.atEnd() {
		return nil
	}
	return p
}

func (c *birCursor) decode(out any) bool {
	d := json.NewDecoder(strings.NewReader(c.rest))
	d.UseNumber()
	if d.Decode(out) != nil {
		return false
	}
	c.rest = c.rest[d.InputOffset():]
	return true
}

func (c *birCursor) string(out *string) bool {
	var ok bool
	*out, ok = c.text()
	return ok
}

func (c *birCursor) statement(s *stmt) bool {
	if !c.take('{') || c.match(`"api_types":`) && (!c.decode(&s.API) || !c.take(',')) {
		return false
	}
	return c.match(`"op":`) && c.string(&s.Op) &&
		(!c.match(`,"name":`) || c.string(&s.Name)) &&
		(!c.match(`,"type":`) || c.string(&s.Type)) &&
		(!c.match(`,"target":`) || c.string(&s.Target)) &&
		(!c.match(`,"parameters":`) || c.decode(&s.Parameters)) &&
		(!c.match(`,"expression":`) || c.expression(&s.Expression, 256)) &&
		(!c.match(`,"requires":`) || c.expression(&s.Requires, 256)) &&
		(!c.match(`,"ensures":`) || c.expression(&s.Ensures, 256)) && c.take('}')
}

func (c *birCursor) expression(out **expr, depth int) bool {
	if depth == 0 || !c.match(`{"op":`) {
		return false
	}
	e := c.nextExpression()
	if !c.string(&e.Op) || c.match(`,"type":`) && !c.string(&e.Type) ||
		c.match(`,"value":`) && !c.value(&e.Value) {
		return false
	}
	if c.match(`,"operands":[`) {
		e.Operands = make([]*expr, 0, 2)
		for {
			var operand *expr
			if !c.expression(&operand, depth-1) {
				return false
			}
			e.Operands = append(e.Operands, operand)
			if c.take(']') {
				break
			}
			if !c.take(',') {
				return false
			}
		}
	}
	*out = e
	return c.take('}')
}

func (c *birCursor) value(out *any) bool {
	if len(c.rest) != 0 && c.rest[0] == '"' {
		v, ok := c.text()
		*out = v
		return ok
	}
	if v, ok := c.boolean(); ok {
		*out = v
		return true
	}
	start := c.rest
	if token, ok := c.intToken(); ok && len(c.rest) != 0 && (c.rest[0] == ',' || c.rest[0] == '}') {
		*out = json.Number(token)
		return true
	}
	c.rest = start
	return c.decode(out)
}
