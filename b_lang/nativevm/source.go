// Native source reader. Parse into expressions first so comprehension binders
// and function-local declarations are checked in their own lexical scopes.
package main

import (
	"encoding/json"
	"fmt"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"text/scanner"
	"unicode"
)

type token struct {
	text         string
	line, column int
}

type callSite struct {
	file, callee string
	line, column int
}

func sourceCallee(e *expr) string {
	switch e.Op {
	case "name":
		return e.Value.(string)
	case "attribute":
		if prefix := sourceCallee(e.Operands[0]); prefix != "" {
			return prefix + "." + e.Value.(string)
		}
	}
	return ""
}

func (p *sourceParser) invokeAt(at token, target *expr, args ...*expr) *expr {
	call := expression("invoke", nil, append([]*expr{target}, args...)...)
	call.site = &callSite{p.file, sourceCallee(target), at.line, at.column}
	return call
}

type sourceParser struct {
	scopedImports bool
	bindings      []string
	preloaded     int
	currencies    map[string]bool
	precedents    []precedent
	tokens        []token
	pos           int
	file, edition string
	permits       map[string]bool
	units         map[string]sourceUnit
	keeping       map[string][]string
	guarded       map[string][][]*expr
	pure          map[string]bool
	domains       map[string][]any
	groups        map[string]sourceGroup
	facts         map[string][]sourceFact
	acquired      map[string]bool
	additions     map[string][][]*expr
	pending       []sourcePending
	tagged        map[string]bool
	builtins      *unitVocabulary
	declaredUnits map[string]unitDeclaration
	importing     map[string]bool
	imports       map[string]string
	readImport    func(string) ([]byte, error)
}

// A pure runner never parses source. Keep regexp compilation reachable
// only from source readers so the linker can omit it from those binaries.
var sourceDecimal struct {
	once    sync.Once
	pattern *regexp.Regexp
}

func decimalLiteral(text string) bool {
	sourceDecimal.once.Do(func() {
		sourceDecimal.pattern = regexp.MustCompile(`^(0|[1-9][0-9]*)(\.[0-9]+)?$`)
	})
	return sourceDecimal.pattern.MatchString(text)
}

func lex(source, file, edition string) []token {
	var s scanner.Scanner
	s.Init(strings.NewReader(source))
	s.Filename = file
	s.IsIdentRune = func(r rune, index int) bool {
		return inRanges(r, casing().NameStart) || (index > 0 && inRanges(r, casing().NameContinue))
	}
	s.Mode = scanner.ScanIdents | scanner.ScanStrings
	s.Whitespace = 1<<' ' | 1<<'\t' | 1<<'\r'
	s.Error = func(s *scanner.Scanner, message string) { fail("E_SYNTAX: %s: %s", s.Pos(), message) }
	var tokens []token
	var delimiters []string
	for {
		r := s.Scan()
		t := s.TokenText()
		line, column := s.Position.Line, s.Position.Column
		if r == scanner.Ident {
			var prev rune
			for _, c := range t {
				if c > 127 && (!sourceProfiles()[edition]["unicode_names"] || inRanges(c, casing().NonNormalized) || prev >= 0x1100 && prev <= 0x1112 && c >= 0x1161 && c <= 0x1175 || prev >= 0xAC00 && prev <= 0xD7A3 && (prev-0xAC00)%28 == 0 && c >= 0x11A8 && c <= 0x11C2) {
					fail("E_SYNTAX: invalid name %s in %s at line %d", t, edition, line)
				}
				prev = c
			}
		}
		if r == '#' && editionMinor(edition) < 14 {
			for s.Peek() != scanner.EOF && s.Peek() != '\n' {
				s.Next()
			}
			continue
		}
		if r == scanner.EOF {
			tokens = append(tokens, token{"<eof>", line, column})
			break
		}
		if r >= '0' && r <= '9' {
			for s.Peek() >= '0' && s.Peek() <= '9' {
				t += string(s.Next())
			}
			if s.Peek() == '.' {
				t += string(s.Next())
				for s.Peek() >= '0' && s.Peek() <= '9' {
					t += string(s.Next())
				}
			}
			if !decimalLiteral(t) {
				fail("E_SYNTAX: %s:%d: invalid decimal %s", file, line, t)
			}
		} else if strings.Contains("-> == != <= >= ?? |> =>", t+string(s.Peek())) && strings.Contains("-=!<>?|", t) && s.Peek() != ' ' {
			t += string(s.Next())
		}
		if t == "\n" && len(delimiters) > 0 && delimiters[len(delimiters)-1] != "{" {
			continue
		}
		switch t {
		case "(", "[", "{":
			delimiters = append(delimiters, t)
		case ")", "]", "}":
			if len(delimiters) > 0 {
				delimiters = delimiters[:len(delimiters)-1]
			}
		}
		tokens = append(tokens, token{t, line, column})
	}
	filtered := make([]token, 0, len(tokens))
	for i := 0; i < len(tokens); i++ {
		if tokens[i].text == "\n" && i+1 < len(tokens) {
			next := tokens[i+1].text
			isElseCase := next == "else" && i+2 < len(tokens) && tokens[i+2].text == "=>"
			if next == "then" || (next == "else" && !isElseCase) ||
				next == "and" || next == "or" || next == "|>" || next == "??" ||
				next == "+" || next == "*" || next == "/" {
				continue
			}
		}
		filtered = append(filtered, tokens[i])
	}
	return filtered
}
func (p *sourceParser) peek() string { return p.tokens[p.pos].text }
func (p *sourceParser) pop() string {
	t := p.peek()
	if t != "<eof>" {
		p.pos++
	}
	return t
}
func (p *sourceParser) accept(t string) bool {
	if p.peek() != t {
		return false
	}
	p.pop()
	return true
}
func (p *sourceParser) problem(format string, args ...any) {
	fail("E_SOURCE: %s:%d: %s", p.file, p.tokens[p.pos].line, fmt.Sprintf(format, args...))
}
func (p *sourceParser) need(t string) {
	if !p.accept(t) {
		p.problem("expected %q, found %q", t, p.peek())
	}
}
func (p *sourceParser) nl() {
	for p.accept("\n") {
	}
}
func ident(s string) bool {
	for i, r := range s {
		if !inRanges(r, casing().NameStart) && (i == 0 || !inRanges(r, casing().NameContinue)) {
			return false
		}
	}
	return s != ""
}
func (p *sourceParser) id() string {
	if !ident(p.peek()) {
		p.problem("expected a name, found %q", p.peek())
	}
	return p.pop()
}

// The reference reader registers all file imports before checking declarations.
// Record only bindings that may not hide an alias. A let expression and a
// match arm, unlike a parameter or a collection binder, may introduce a local.
func (p *sourceParser) bindingName() string {
	n := p.id()
	if p.edition == "0.39-preview" {
		p.bindings = append(p.bindings, n)
	}
	return n
}
func expression(op string, value any, kids ...*expr) *expr {
	return &expr{Op: op, Value: value, Operands: kids}
}
func literal(v any) *expr { return expression("literal", v) }
func (p *sourceParser) typ() string {
	n := p.id()
	for p.accept(".") {
		n += "." + p.id()
	}
	if p.accept("[") {
		args := []string{p.typ()}
		for p.accept(",") {
			args = append(args, p.typ())
		}
		p.need("]")
		n += "[" + strings.Join(args, ", ") + "]"
	}
	return n
}
func (p *sourceParser) annotation() string {
	if p.accept(":") {
		return p.typ()
	}
	return ""
}
func (p *sourceParser) list(end string) []*expr {
	var args []*expr
	p.nl()
	if p.accept(end) {
		return args
	}
	for {
		if end == ")" && ident(p.peek()) && p.tokens[p.pos+1].text == ":" {
			p.feature("named_arg")
			key := p.id()
			p.need(":")
			p.nl()
			args = append(args, expression("named_arg", key, p.parse(0)))
		} else {
			args = append(args, p.parse(0))
		}
		p.nl()
		if p.accept(end) {
			return args
		}
		p.need(",")
		p.nl()
		if p.accept(end) {
			return args
		}
	}
}

var precedence = map[string]int{"|>": 1, "??": 2, "or": 3, "and": 4, "==": 5, "!=": 5, "<": 5, ">": 5, "<=": 5, ">=": 5, "in": 5, "as": 6, "+": 7, "-": 7, "*": 8, "/": 8, "%": 8, "to": 9}
var operators = map[string]string{"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod", "and": "and", "or": "or", "in": "contains", "??": "coalesce"}

func (p *sourceParser) parse(min int) *expr { return p.binary(min, false) }
func (p *sourceParser) binary(min int, noIn bool) *expr {
	left := p.primary(noIn)
	for {
		op := p.peek()
		level := precedence[op]
		if level == 0 || level < min || (noIn && op == "in") {
			return left
		}
		p.pop()
		switch op {
		case "as":
			p.feature("convert", "unit_tag")
		case "to":
			p.feature("unit_convert")
		case "??":
			p.feature("coalesce")
		case "|>":
			p.feature("pipe")
		case "in":
			p.feature("membership")
		}
		p.nl()
		if op == "as" || op == "to" {
			u := p.id()
			if p.accept("per") {
				u += " per " + p.id()
			}
			left = expression(op, u, left)
			continue
		}
		next := level + 1
		if op == "??" {
			next = level
		}
		rightAt := p.tokens[p.pos]
		right := p.binary(next, noIn)
		if op == "|>" {
			if right.Op != "invoke" {
				right = p.invokeAt(rightAt, right)
			}
			right.Operands = append([]*expr{right.Operands[0], left}, right.Operands[1:]...)
			left = right
			continue
		}
		if k, ok := operators[op]; ok {
			left = expression(k, nil, left, right)
		} else {
			left = expression("cmp", op, left, right)
		}
	}
}
func (p *sourceParser) recordEntries(end string, eq bool) ([]string, []*expr) {
	var keys []string
	var vals []*expr
	p.nl()
	for !p.accept(end) {
		k := p.id()
		keys = append(keys, k)
		var v *expr
		if p.accept(":") || p.accept("=") {
			p.nl()
			v = p.parse(0)
		} else {
			if eq {
				p.problem("expected field value")
			}
			v = expression("name", k)
		}
		vals = append(vals, v)
		if p.peek() != end {
			if !p.accept(",") && !p.accept(";") && p.peek() != "\n" {
				p.problem("expected field separator")
			}
		}
		p.nl()
	}
	return keys, vals
}
func (p *sourceParser) atom() *expr { return p.primary(false) }
func (p *sourceParser) primary(noIn bool) *expr {
	start := p.tokens[p.pos]
	t := p.pop()
	var e *expr
	switch {
	case t == "(":
		p.nl()
		e = p.parse(0)
		p.nl()
		p.need(")")
	case t == "-" || t == "not":
		op := "neg"
		if t == "not" {
			op = "not"
		}
		e = expression(op, nil, p.binary(10, false))
	case t == "true" || t == "false":
		e = literal(t == "true")
	case t == "none":
		e = literal(nil)
	case strings.HasPrefix(t, "\""):
		var v string
		if err := json.Unmarshal([]byte(t), &v); err != nil {
			p.problem("invalid string")
		}
		e = literal(v)
	case decimalLiteral(t):
		e = literal(json.Number(t))
		if _, ok := p.units[p.peek()]; ok {
			p.feature("quantity")
			u := p.pop()
			if p.declaredUnits[u].tagOnly {
				fail("E_UNIT: %s is a scalar tag, not a physical unit", u)
			}
			if p.accept("per") {
				u += " per " + p.id()
			}
			e = expression("quantity", u, e)
		}
	case t == "if":
		p.feature("conditional")
		p.nl()
		c := p.parse(0)
		p.nl()
		p.need("then")
		p.nl()
		a := p.parse(0)
		p.nl()
		p.need("else")
		p.nl()
		e = expression("conditional", nil, c, a, p.binary(0, noIn))
	case t == "let":
		p.feature("let_expr")
		key := p.id()
		typ := p.annotation()
		p.need("=")
		p.nl()
		v := p.binary(0, true)
		p.nl()
		p.need("in")
		p.nl()
		e = expression("bind", key, v, p.parse(0))
		e.Type = typ
	case t == "[":
		p.nl()
		if p.accept("]") {
			e = expression("list", nil)
			break
		}
		v := p.parse(0)
		if p.accept("for") {
			e = p.comprehension("list", nil, v, "]")
			break
		}
		vs := []*expr{v}
		p.nl()
		for p.accept(",") {
			p.nl()
			if p.peek() == "]" {
				break
			}
			vs = append(vs, p.parse(0))
			p.nl()
		}
		p.need("]")
		e = expression("list", nil, vs...)
	case t == "{":
		p.feature("dict_literal")
		p.nl()
		if p.accept("}") {
			e = expression("dict", nil)
			break
		}
		if ident(p.peek()) && p.tokens[p.pos+1].text == "=" {
			keys, vs := p.recordEntries("}", true)
			op := "record"
			if p.edition == "0.39-preview" {
				op = "record_equals"
			}
			e = expression(op, keys, vs...)
			break
		}
		k := p.parse(0)
		p.need(":")
		v := p.parse(0)
		if p.accept("for") {
			e = p.comprehension("dict", k, v, "}")
			break
		}
		arr := []*expr{k, v}
		p.nl()
		for p.accept(",") {
			p.nl()
			if p.peek() == "}" {
				break
			}
			k = p.parse(0)
			p.need(":")
			arr = append(arr, k, p.parse(0))
			p.nl()
		}
		p.need("}")
		e = expression("dict", nil, arr...)
	case t == "record" && p.accept("{"):
		p.feature("record_lit")
		keys, vs := p.recordEntries("}", false)
		e = expression("record", keys, vs...)
	case t == "summarize" && ident(p.peek()) && p.tokens[p.pos+1].text == "in":
		p.feature("summary")
		e = p.summary()
	case t == "cases" && ident(p.peek()) && p.peek() != "then" && p.peek() != "else" && p.tokens[p.pos+1].text == "{":
		p.feature("case_table")
		pivot := p.id()
		p.need("{")
		p.nl()
		var cond, values []*expr
		for !p.accept("else") {
			op := p.pop()
			if precedence[op] != 5 || op == "in" {
				p.problem("invalid cases comparison %s", op)
			}
			v := p.atom()
			p.need("=>")
			p.nl()
			cond = append(cond, expression("cmp", op, expression("name", pivot), v))
			values = append(values, p.parse(0))
			p.accept(";")
			p.nl()
		}
		p.need("=>")
		p.nl()
		e = p.parse(0)
		p.accept(";")
		p.nl()
		p.need("}")
		for i := len(cond) - 1; i >= 0; i-- {
			e = expression("conditional", nil, cond[i], values[i], e)
		}
	case t == "count" && (p.peek() == "adjacent" || p.peek() == "earlier"):
		p.feature("history_count")
		mode := p.pop()
		before := p.bindingName()
		p.need(",")
		p.nl()
		now := p.bindingName()
		p.need("in")
		p.nl()
		source := p.parse(0)
		p.nl()
		p.need("where")
		p.nl()
		e = expression("history_count", map[string]any{"past": before, "current": now, "mode": mode}, source, p.parse(0))
	case t == "match":
		scrut := p.parse(0)
		p.need("{")
		p.nl()
		var armMeta [][]any
		armExprs := []*expr{scrut}
		for !p.accept("}") {
			pat := p.id()
			for p.accept(".") {
				pat += "." + p.id()
			}
			binders := []any{}
			if p.accept("(") {
				p.nl()
				if !p.accept(")") {
					for {
						binders = append(binders, p.id())
						p.nl()
						if p.accept(",") {
							p.nl()
							if p.peek() == ")" {
								p.pop()
								break
							}
							continue
						}
						p.need(")")
						break
					}
				}
			}
			p.need("=>")
			p.nl()
			body := p.parse(0)
			armMeta = append(armMeta, []any{pat, binders})
			armExprs = append(armExprs, body)
			if p.peek() != "}" && p.peek() != "\n" && !p.accept(",") && !p.accept(";") {
				p.problem("expected match arm separator")
			}
			p.nl()
		}
		e = expression("match_raw", armMeta, armExprs...)
	case ident(t) && unicode.IsUpper([]rune(t)[0]) && p.accept("{"):
		p.feature("named_record_literal")
		keys, vs := p.recordEntries("}", true)
		op := "record"
		if p.edition == "0.39-preview" {
			op = "record_equals"
		}
		e = expression(op, keys, vs...)
		e.Type = t
	case ident(t):
		e = expression("name", t)
	default:
		p.problem("unexpected expression token %q", t)
	}
	for {
		switch {
		case p.accept("("):
			args := p.list(")")
			e = p.invokeAt(start, e, args...)
		case p.accept("."):
			e = expression("attribute", p.id(), e)
		case p.accept("["):
			p.nl()
			idx := p.parse(0)
			p.nl()
			p.need("]")
			e = expression("subscript", nil, e, idx)
		case p.accept("with"):
			p.feature("record_with")
			p.need("{")
			keys, vs := p.recordEntries("}", false)
			e = expression("record_with", keys, append([]*expr{e}, vs...)...)
		default:
			return e
		}
	}
}
func (p *sourceParser) comprehension(shape string, k, v *expr, end string) *expr {
	if shape == "dict" {
		p.feature("dict_each")
	} else {
		p.feature("list_each", "list_comp")
	}
	names := []string{p.bindingName()}
	if p.accept(",") {
		names = append(names, p.bindingName())
	}
	p.need("in")
	source := p.parse(0)
	args := []*expr{source}
	if k != nil {
		args = append(args, k)
	}
	args = append(args, v)
	if p.accept("where") {
		p.nl()
		args = append(args, p.parse(0))
	}
	p.nl()
	p.need(end)
	return expression("each", map[string]any{"binders": names, "shape": shape}, args...)
}

// An unparenthesized "in" ends a let value. Further local bindings
// may then parse as top-level declarations until the function result.
type bindingHint struct {
	delimiter *token
	indent    int
}

func (p *sourceParser) function(hint *bindingHint) *stmt {
	f := stmt{Op: "fn", Name: p.bindingName()}
	p.need("(")
	p.nl()
	if !p.accept(")") {
		for {
			k := p.bindingName()
			p.need(":")
			f.Parameters = append(f.Parameters, field{k, p.typ()})
			p.nl()
			if p.accept(")") {
				break
			}
			p.need(",")
			p.nl()
			if p.accept(")") {
				break
			}
		}
	}
	if p.accept("->") {
		f.Type = p.typ()
	}
	p.pure[f.Name] = p.accept("pure")
	if p.pure[f.Name] {
		p.feature("fn_pure")
	}
	if p.accept("requires") {
		p.feature("fn_requires")
		f.Requires = p.parse(0)
	}
	if p.accept("ensures") {
		p.feature("fn_ensures")
		f.Ensures = p.parse(0)
	}
	if p.accept("by") {
		p.feature("learned_stmt")
		p.need("examples")
		if f.Type == "" {
			p.problem("a learned function needs a result type")
		}
		f.Expression = expression("learn", nil)
		return &f
	}
	p.need("=")
	p.nl()
	var locals []*expr
	for p.accept("let") {
		indent := p.tokens[p.pos-1].column
		key := p.id()
		typ := p.annotation()
		p.need("=")
		p.nl()
		v := p.binary(0, true)
		local := expression("bind", key, v)
		local.Type = typ
		locals = append(locals, local)
		if p.accept("in") {
			p.feature("let_expr")
			if indent > 1 && p.peek() != "\n" {
				*hint = bindingHint{&p.tokens[p.pos-1], indent}
			}
		} else {
			p.feature("local")
			if p.peek() != "\n" {
				p.problem("expected a local binding body")
			}
		}
		p.nl()
	}
	f.Expression = p.parse(0)
	for i := len(locals) - 1; i >= 0; i-- {
		locals[i].Operands = append(locals[i].Operands, f.Expression)
		f.Expression = locals[i]
	}
	return &f
}
func (p *sourceParser) read() *program {
	var modules []stmt
	var hint bindingHint
	pr := &program{Schema: "bir", Version: 2, Rules: 1, Edition: p.edition, Statements: []stmt{}}
	if p.edition == "0.1" {
		pr.Rules = 2
	}
	for {
		before := p.pos
		p.nl()
		if p.peek() == "<eof>" {
			break
		}
		at := p.tokens[p.pos]
		if p.pos != before+1 || at.column != hint.indent || at.text == "fn" {
			hint = bindingHint{}
		}
		tok := p.pop()
		switch tok {
		case "know", "domain", "group", "next", "also", "example", "permit", "record", "currency":
			p.feature(tok + "_stmt")
		case "unit":
			p.feature("unit_base_stmt")
		}
		var s stmt
		switch tok {
		case "style", "state", "action", "view":
			fail("E_BACKEND: %s requires the web target (b build --target web)", tok)
		case "fn":
			s = *p.function(&hint)
		case "let":
			s.Op = "let"
			s.Name = p.bindingName()
			s.Type = p.annotation()
			p.need("=")
			p.nl()
			s.Expression = p.parse(0)
		case "print", "assert", "probe":
			if tok == "probe" {
				p.feature("probe_stmt")
			}
			s.Op = tok
			s.Expression = p.parse(0)
		case "permit":
			if p.permits != nil || len(pr.Statements) != 0 {
				fail("E_EFFECT: permit must precede all declarations")
			}
			p.permits = map[string]bool{}
			p.need("[")
			if !p.accept("]") {
				for {
					n := p.id()
					if p.permits[n] || (n != "console" && n != "foreign") {
						fail("E_EFFECT: unknown or duplicate permission %s", n)
					}
					p.permits[n] = true
					if p.accept("]") {
						break
					}
					p.need(",")
				}
			}
			s.Op = "permit"
		case "record":
			name := p.bindingName()
			if p.declaredDimension(name) {
				fail("E_NAME: redefinition of %s", name)
			}
			p.need("{")
			p.nl()
			var fields []field
			for !p.accept("}") {
				k := p.id()
				p.need(":")
				fields = append(fields, field{k, p.typ()})
				if p.peek() != "}" && p.peek() != "\n" && !p.accept(",") && !p.accept(";") {
					p.problem("expected field separator")
				}
				p.nl()
			}
			pr.Records = append(pr.Records, record{sourceFile: p.file, Name: name, Fields: fields})
			s.Op = "record"
			s.Name = name
		case "enum":
			name := p.bindingName()
			if p.declaredDimension(name) {
				fail("E_NAME: redefinition of %s", name)
			}
			p.need("{")
			p.nl()
			var variants []enumVariant
			for !p.accept("}") {
				vname := p.id()
				var vfields []field
				if p.accept("(") {
					p.nl()
					idx := 0
					for !p.accept(")") {
						var fn, ft string
						if ident(p.peek()) && p.tokens[p.pos+1].text == ":" {
							fn = p.id()
							p.need(":")
							ft = p.typ()
						} else {
							fn = fmt.Sprintf("_%d", idx)
							ft = p.typ()
						}
						vfields = append(vfields, field{fn, ft})
						idx++
						p.nl()
						if p.accept(",") {
							p.nl()
							continue
						}
						p.need(")")
						break
					}
				}
				variants = append(variants, enumVariant{Name: vname, Fields: vfields})
				if p.peek() != "}" && p.peek() != "\n" && !p.accept(",") && !p.accept(";") {
					p.problem("expected enum variant separator")
				}
				p.nl()
			}
			pr.Enums = append(pr.Enums, enumDecl{Name: name, Variants: variants})
			s.Op = "enum"
			s.Name = name
		case "import":
			rawPath := p.pop()
			if !strings.HasPrefix(rawPath, "\"") {
				p.problem("import expects a quoted relative path")
			}
			var relPath string
			if err := json.Unmarshal([]byte(rawPath), &relPath); err != nil {
				p.problem("invalid import path: %v", err)
			}
			p.need("as")
			alias := p.id()
			if p.imports == nil {
				p.imports = map[string]string{}
			}
			if _, dup := p.imports[alias]; dup {
				fail("E_NAME: duplicate import alias %s", alias)
			}
			if p.edition == "0.39-preview" {
				// Like Path.with_suffix on a suffix-less import. Resolve before
				// the cycle check and before recording native source receipts.
				base := filepath.Base(relPath)
				if ext := filepath.Ext(base); ext == "" || ext == "." || ext == base {
					relPath += ".bee"
				}
			}
			baseDir := filepath.Dir(p.file)
			absPath, err := filepath.Abs(filepath.Join(baseDir, relPath))
			if err != nil {
				fail("E_IMPORT: %v", err)
			}
			if p.importing == nil {
				p.importing = map[string]bool{}
			}
			selfAbs, _ := filepath.Abs(p.file)
			p.importing[selfAbs] = true
			if p.importing[absPath] {
				fail("E_IMPORT_CYCLE: circular .bee import involving %s", relPath)
			}
			read := p.readImport
			if read == nil {
				read = os.ReadFile
			}
			rawBytes, err := read(absPath)
			if err != nil {
				fail("E_IMPORT: cannot read %s: %v", relPath, err)
			}
			p.importing[absPath] = true
			child := sourceParser{
				tokens: lex(string(rawBytes), absPath, p.edition),
				file:   absPath, edition: p.edition,
				currencies: maps.Clone(p.currencies),
				pure:       map[string]bool{}, domains: map[string][]any{},
				groups: map[string]sourceGroup{}, facts: map[string][]sourceFact{},
				acquired: map[string]bool{}, additions: map[string][][]*expr{},
				keeping: map[string][]string{}, guarded: map[string][][]*expr{},
				importing: p.importing, imports: map[string]string{},
				readImport: p.readImport, scopedImports: p.scopedImports,
			}
			// Preview imports start from the physical vocabulary, just like
			// the reference compiler. Neither client declarations nor generated
			// aliases from an earlier sibling become ambient unit definitions.
			if p.builtins != nil {
				child.initPreviewUnits(p.builtins)
			} else {
				child.units = maps.Clone(p.units)
				child.tagged = maps.Clone(p.tagged)
			}
			part := child.read()
			delete(p.importing, absPath)
			prefix := "__m_" + alias + "__"
			p.imports[alias] = prefix
			prefixModule(part, prefix, &child, p)
			pr.Records = append(pr.Records, part.Records...)
			pr.Enums = append(pr.Enums, part.Enums...)
			if p.edition == "0.39-preview" {
				// Check imported declarations first, so that a module cannot
				// capture values or functions declared earlier by its client.
				modules = append(modules, part.Statements...)
			} else {
				pr.Statements = append(pr.Statements, part.Statements...)
			}
			s.Op = "permit"
		case "unit", "currency":
			p.declareUnit(tok)
			s.Op = tok
		case "domain", "group":
			name := p.id()
			domain := name
			if tok == "group" {
				p.need("of")
				domain = p.id()
			}
			p.need(":")
			var vs []any
			for {
				vs = append(vs, p.factValue())
				if !p.accept(",") {
					break
				}
			}
			if tok == "group" {
				if _, ok := p.groups[name]; ok {
					fail("E_DOMAIN: duplicate group %s", name)
				}
				known, ok := p.domains[domain]
				if !ok {
					fail("E_DOMAIN: unknown domain %s", domain)
				}
				validateMembers(name, vs, known)
				p.groups[name] = sourceGroup{domain, vs}
			} else {
				if _, ok := p.domains[name]; ok {
					fail("E_DOMAIN: duplicate %s", name)
				}
				validateMembers(name, vs, nil)
				p.domains[name] = vs
			}
			s.Op = "permit"
		case "know":
			name := p.id()
			if !p.acquired[name] {
				text, ok := knowledge()[name]
				if !ok {
					p.problem("unknown knowledge package %s", name)
				}
				p.acquired[name] = true
				child := *p
				child.file = name + ".bee"
				child.tokens = lex(text, child.file, child.edition)
				child.pos = 0
				part := child.read()
				pr.Statements = append(pr.Statements, part.Statements...)
				pr.Records = append(pr.Records, part.Records...)
				p.pending = child.pending
			}
			s.Op = "permit"
		case "example":
			name := p.id()
			p.need("(")
			args := p.list(")")
			p.need("==")
			v := p.parse(0)
			es := []*expr{expression("invoke", nil, append([]*expr{expression("name", name)}, args...)...), v}
			if p.accept("within") {
				fail("E_EXAMPLE: within applies to foreign examples")
			}
			var old *expr
			if p.accept("was") {
				old = p.atom()
			}
			p.addFact(name, args, v, old, len(es) == 3)
			s = stmt{Op: "example_check", Target: name, Expression: expression("example", nil, es...)}
		case "also":
			name := p.id()
			p.need("(")
			args := p.list(")")
			p.additions[name] = append(p.additions[name], args)
			if p.accept("like") {
				p.feature("also_like")
				p.need("(")
				p.precedents = append(p.precedents, precedent{name, args, p.list(")")})
			}
			if p.accept("keeping") {
				seen := map[string]bool{}
				for {
					n := p.id()
					if seen[n] {
						p.problem("duplicate name in keeping")
					}
					seen[n] = true
					p.keeping[name] = append(p.keeping[name], n)
					if !p.accept(",") {
						break
					}
				}
			}
			s.Op = "permit"
		case "next":
			name := p.id()
			p.need("when")
			cond := p.parse(0)
			p.need("=>")
			value := p.parse(0)
			p.pending = append(p.pending, sourcePending{name, cond, value})
			s.Op = "permit"
		case "use", "foreign", "adopt":
			p.problem("foreign libraries use the hosted toolchain")
		default:
			if in := hint.delimiter; in != nil {
				fail("E_SOURCE: %s:%d:%d: 'in' starts the let body, leaving %q outside the function on line %d. For membership use (value in collection)", p.file, in.line, in.column, tok, at.line)
			}
			p.problem("unsupported source statement %q", tok)
		}
		if tok != "let" && tok != "fn" {
			hint = bindingHint{}
		}
		pr.Statements = append(pr.Statements, s)
		if p.peek() != "<eof>" && p.peek() != "\n" {
			p.problem("unexpected %q after %s", p.peek(), tok)
		}
	}
	if len(modules) != 0 {
		p.preloaded = len(modules)
		pr.Statements = append(modules, pr.Statements...)
	}
	for _, name := range p.bindings {
		if p.imports[name] != "" {
			fail("E_NAME: binding hides module %s", name)
		}
	}
	return pr
}

func prefixTypeStr(t string, renamed, aliases map[string]string) string {
	if r, ok := renamed[t]; ok {
		return r
	}
	base, args := descriptor(t)
	if r, ok := renamed[base]; ok {
		base = r
	} else if head, rest, ok := strings.Cut(base, "."); ok && aliases[head] != "" {
		base = aliases[head] + "." + rest
	}
	if len(args) == 0 {
		if len(aliases) == 0 {
			return t
		}
		return base
	}
	for i, a := range args {
		args[i] = prefixTypeStr(a, renamed, aliases)
	}
	return base + "[" + strings.Join(args, ", ") + "]"
}

func prefixModule(part *program, prefix string, child, parent *sourceParser) {
	renamed := map[string]string{}
	var aliases map[string]string
	if len(child.imports) > 0 && (parent.scopedImports || parent.edition == "0.39-preview") {
		// Source builds flatten the compiled imports, but a module's
		// private import aliases must not resolve in the importing file's scope.
		// Use names the source cannot spell and map them to the new prefixes.
		aliases = map[string]string{}
		for _, alias := range sortedModuleNames(child.imports) {
			internal := fmt.Sprintf("@bee_import_%d", len(parent.imports))
			aliases[alias] = internal
			parent.imports[internal] = prefix + child.imports[alias]
		}
	}
	for i := range part.Records {
		old := part.Records[i].Name
		renamed[old] = prefix + old
		part.Records[i].Name = prefix + old
	}
	for i := range part.Enums {
		old := part.Enums[i].Name
		renamed[old] = prefix + old
		part.Enums[i].Name = prefix + old
	}
	for i := range part.Statements {
		s := &part.Statements[i]
		if (s.Op == "fn" || s.Op == "let") && s.Name != "" {
			old := s.Name
			renamed[old] = prefix + old
			s.Name = prefix + old
			if child.pure[old] {
				parent.pure[s.Name] = true
			}
		}
		if (s.Op == "record" || s.Op == "enum") && s.Name != "" {
			s.Name = prefix + s.Name
		}
	}
	parent.importUnitDeclarations(child)
	for k, v := range child.units {
		if _, exists := parent.units[k]; !exists {
			parent.units[k] = v
		}
		parent.units[prefix+k] = v
	}
	for k, v := range child.tagged {
		if v {
			parent.tagged[k] = true
			parent.tagged[prefix+k] = true
		}
	}
	for i := range part.Records {
		for j := range part.Records[i].Fields {
			part.Records[i].Fields[j].Type = prefixTypeStr(part.Records[i].Fields[j].Type, renamed, aliases)
		}
	}
	for i := range part.Enums {
		for j := range part.Enums[i].Variants {
			for k := range part.Enums[i].Variants[j].Fields {
				part.Enums[i].Variants[j].Fields[k].Type = prefixTypeStr(part.Enums[i].Variants[j].Fields[k].Type, renamed, aliases)
			}
		}
	}
	var rewriteExpr func(*expr, map[string]bool)
	rewriteExpr = func(e *expr, locals map[string]bool) {
		if e == nil {
			return
		}
		if e.Type != "" {
			e.Type = prefixTypeStr(e.Type, renamed, aliases)
		}
		switch e.Op {
		case "attribute":
			head := e.Operands[0]
			if head.Op == "name" {
				alias := head.Value.(string)
				if internal := aliases[alias]; internal != "" && !locals[alias] {
					head.Value = internal
					return
				}
			}
		case "name":
			if s, ok := e.Value.(string); ok && !locals[s] {
				if r, found := renamed[s]; found {
					e.Value = r
				}
			}
		case "bind", "let_expr":
			rewriteExpr(e.Operands[0], locals)
			nextLoc := map[string]bool{}
			for k, v := range locals {
				nextLoc[k] = v
			}
			nextLoc[e.Value.(string)] = true
			rewriteExpr(e.Operands[1], nextLoc)
			return
		case "each", "summarize", "history_count":
			if len(aliases) != 0 {
				rewriteExpr(e.Operands[0], locals)
				nextLoc := map[string]bool{}
				for k, v := range locals {
					nextLoc[k] = v
				}
				d := e.Value.(map[string]any)
				switch e.Op {
				case "each":
					for _, binder := range d["binders"].([]string) {
						nextLoc[binder] = true
					}
				case "summarize":
					nextLoc[d["binder"].(string)] = true
				case "history_count":
					nextLoc[d["past"].(string)] = true
					nextLoc[d["current"].(string)] = true
				}
				for _, operand := range e.Operands[1:] {
					rewriteExpr(operand, nextLoc)
				}
				return
			}
		case "match_raw":
			rewriteExpr(e.Operands[0], locals)
			arms := e.Value.([][]any)
			for i, arm := range arms {
				pat := arm[0].(string)
				if dot := strings.IndexByte(pat, '.'); dot > 0 {
					head := pat[:dot]
					if internal := aliases[head]; internal != "" {
						arm[0] = internal + pat[dot:]
					} else if r, found := renamed[head]; found {
						arm[0] = r + pat[dot:]
					}
				}
				nextLoc := map[string]bool{}
				for k, v := range locals {
					nextLoc[k] = v
				}
				for _, b := range arm[1].([]any) {
					nextLoc[b.(string)] = true
				}
				rewriteExpr(e.Operands[i+1], nextLoc)
			}
			return
		}
		for _, ch := range e.Operands {
			rewriteExpr(ch, locals)
		}
	}
	for i := range part.Statements {
		s := &part.Statements[i]
		s.Type = prefixTypeStr(s.Type, renamed, aliases)
		loc := map[string]bool{}
		for j := range s.Parameters {
			s.Parameters[j].Type = prefixTypeStr(s.Parameters[j].Type, renamed, aliases)
			loc[s.Parameters[j].Name] = true
		}
		rewriteExpr(s.Requires, loc)
		rewriteExpr(s.Expression, loc)
		if (len(aliases) != 0 || parent.edition == "0.39-preview") && s.Op == "fn" {
			loc["result"] = true
		}
		rewriteExpr(s.Ensures, loc)
	}
}
