package main

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode"
)

// An object keeps source/JSON insertion order, including after key replacement.
type object struct {
	keys  []string
	data  map[string]any
	small *[4]any
}

// Typed JSON already has a stable schema. Inline its smallest rows in one
// allocation, without a per-row hash table. The schema keys are shared.
type smallObject struct {
	object
	cells [4]any
}

func newTypedObject(keys []string) *object {
	if len(keys) > 4 {
		return &object{keys: keys, data: make(map[string]any, len(keys))}
	}
	row := &smallObject{}
	row.keys = keys
	row.small = &row.cells
	return &row.object
}

func (o *object) lookup(k string) (any, bool) {
	if o.small != nil {
		for i, key := range o.keys {
			if key == k {
				return o.small[i], true
			}
		}
		return nil, false
	}
	v, ok := o.data[k]
	return v, ok
}

func (o *object) value(i int) any {
	if o.small != nil {
		return o.small[i]
	}
	return o.data[o.keys[i]]
}

func (o *object) setTyped(i int, v any) {
	if o.small != nil {
		o.small[i] = v
	} else {
		o.data[o.keys[i]] = v
	}
}

func newObject() *object { return &object{data: map[string]any{}} }
func (o *object) set(k string, v any) {
	if o.small != nil {
		// A general write can add a field. Preserve order and avoid
		// changing the shared schema or widening another row.
		o.data = make(map[string]any, len(o.keys)+1)
		for i, key := range o.keys {
			o.data[key] = o.small[i]
		}
		o.small = nil
	}
	if _, ok := o.data[k]; !ok {
		o.keys = append(o.keys, k)
	}
	o.data[k] = v
}
func (o *object) copy() *object {
	v := newObject()
	for i, k := range o.keys {
		v.set(k, o.value(i))
	}
	return v
}
func integer(i int) *big.Int { return big.NewInt(int64(i)) }
func number(v json.Number) any {
	s := string(v)
	if !strings.ContainsAny(s, ".eE") {
		if n, ok := new(big.Int).SetString(s, 10); ok {
			return n
		}
	}
	f, err := v.Float64()
	if err != nil && !math.IsInf(f, 0) {
		fail("E_VALUE: invalid number %s", s)
	}
	return f
}
func num(v any) float64 {
	switch x := v.(type) {
	case float64:
		return x
	case *big.Int:
		f, _ := x.Float64()
		if math.IsInf(f, 0) {
			fail("E_VALUE: Int outside Float range")
		}
		return f
	}
	fail("E_TYPE: expected a number")
	return 0
}
func exactInt(f float64) *big.Int {
	if math.IsInf(f, 0) || math.IsNaN(f) {
		fail("E_VALUE: nonfinite number")
	}
	i, _ := new(big.Float).SetFloat64(f).Int(nil)
	return i
}
func floatText(f float64) string {
	if math.IsInf(f, 1) {
		return "inf"
	}
	if math.IsInf(f, -1) {
		return "-inf"
	}
	if math.IsNaN(f) {
		return "nan"
	}
	a := math.Abs(f)
	if a != 0 && (a < 1e-4 || a >= 1e16) {
		return strconv.FormatFloat(f, 'e', -1, 64)
	}
	s := strconv.FormatFloat(f, 'f', -1, 64)
	if !strings.Contains(s, ".") {
		s += ".0"
	}
	return s
}
func quote(s string, repr bool) string {
	var out strings.Builder
	quoteInto(&out, s, repr)
	return out.String()
}

func quoteInto(b *strings.Builder, s string, repr bool) {
	q := '"'
	if repr && (!strings.Contains(s, "'") || strings.Contains(s, "\"")) {
		q = '\''
	}
	b.WriteRune(q)
	for _, r := range s {
		switch r {
		case q, '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		default:
			if !repr && r == '\b' {
				b.WriteString(`\b`)
			} else if !repr && r == '\f' {
				b.WriteString(`\f`)
			} else if !repr && r < 32 {
				fmt.Fprintf(b, `\u%04x`, r)
			} else if repr && r != ' ' && !unicode.IsPrint(r) {
				if r < 256 {
					fmt.Fprintf(b, `\x%02x`, r)
				} else if r <= 65535 {
					fmt.Fprintf(b, `\u%04x`, r)
				} else {
					fmt.Fprintf(b, `\U%08x`, r)
				}
			} else {
				b.WriteRune(r)
			}
		}
	}
	b.WriteRune(q)
}

// mode is print/repr for language output, json/compact for the two JSON words.
func render(v any, mode string) string {
	isJSON := mode == "json" || mode == "compact"
	sep, colon := ", ", ": "
	if mode == "compact" {
		sep, colon = ",", ":"
	}
	if isJSON {
		switch v.(type) {
		case []any, *object:
			var out strings.Builder
			renderJSONInto(&out, v, mode, sep, colon)
			return out.String()
		}
	}
	child := mode
	if !isJSON {
		child = "repr"
	}
	switch x := v.(type) {
	case nil:
		if isJSON {
			return "null"
		}
		return "None"
	case bool:
		if isJSON {
			return strconv.FormatBool(x)
		}
		if x {
			return "True"
		}
		return "False"
	case *big.Int:
		return x.String()
	case float64:
		if math.IsInf(x, 0) || math.IsNaN(x) {
			if mode == "compact" {
				fail("E_VALUE: nonfinite JSON number")
			}
			if isJSON {
				if math.IsNaN(x) {
					return "NaN"
				}
				if x < 0 {
					return "-Infinity"
				}
				return "Infinity"
			}
		}
		return floatText(x)
	case string:
		if mode == "print" {
			return x
		}
		return quote(x, !isJSON)
	case []any:
		parts := make([]string, len(x))
		for i, a := range x {
			parts[i] = render(a, child)
		}
		return "[" + strings.Join(parts, sep) + "]"
	case *object:
		parts := make([]string, len(x.keys))
		for i, k := range x.keys {
			parts[i] = quote(k, !isJSON) + colon + render(x.value(i), child)
		}
		return "{" + strings.Join(parts, sep) + "}"
	}
	fail("E_TYPE: not a printable B value")
	return ""
}

// Render a whole JSON collection into one buffer. Its textual form is
// unchanged, including order, spacing and the two policies for nonfinite
// numbers. Scalar formatting continues to use the established rules.
func renderJSONInto(out *strings.Builder, v any, mode, sep, colon string) {
	switch x := v.(type) {
	case []any:
		out.WriteByte('[')
		for i, value := range x {
			if i != 0 {
				out.WriteString(sep)
			}
			renderJSONInto(out, value, mode, sep, colon)
		}
		out.WriteByte(']')
	case *object:
		out.WriteByte('{')
		for i, key := range x.keys {
			if i != 0 {
				out.WriteString(sep)
			}
			quoteInto(out, key, false)
			out.WriteString(colon)
			renderJSONInto(out, x.value(i), mode, sep, colon)
		}
		out.WriteByte('}')
	case string:
		quoteInto(out, x, false)
	case *big.Int:
		if x.IsInt64() {
			var digits [20]byte
			out.Write(strconv.AppendInt(digits[:0], x.Int64(), 10))
		} else {
			out.WriteString(x.String())
		}
	default:
		out.WriteString(render(v, mode))
	}
}

func parseJSON(s string) any {
	d := json.NewDecoder(strings.NewReader(s))
	d.UseNumber()
	v := jsonValue(d)
	if _, err := d.Token(); err != io.EOF {
		fail("E_VALUE: trailing JSON data")
	}
	return v
}
func jsonValue(d *json.Decoder) any {
	t, err := d.Token()
	if err != nil {
		fail("E_VALUE: invalid JSON: %v", err)
	}
	switch x := t.(type) {
	case json.Number:
		return number(x)
	case json.Delim:
		if x == '[' {
			a := []any{}
			for d.More() {
				a = append(a, jsonValue(d))
			}
			_, err = d.Token()
			if err != nil {
				fail("E_VALUE: %v", err)
			}
			return a
		}
		if x == '{' {
			o := newObject()
			for d.More() {
				k, err := d.Token()
				if err != nil {
					fail("E_VALUE: %v", err)
				}
				o.set(k.(string), jsonValue(d))
			}
			_, err = d.Token()
			if err != nil {
				fail("E_VALUE: %v", err)
			}
			return o
		}
		fail("E_VALUE: invalid JSON delimiter")
	}
	return t
}
func descriptor(s string) (string, []string) {
	i := strings.IndexByte(s, '[')
	if i < 0 {
		return s, nil
	}
	require(strings.HasSuffix(s, "]"), "invalid type descriptor")
	body := s[i+1 : len(s)-1]
	start, depth := 0, 0
	var parts []string
	for j, r := range body {
		switch r {
		case '[':
			depth++
		case ']':
			depth--
		case ',':
			if depth == 0 {
				parts = append(parts, strings.TrimSpace(body[start:j]))
				start = j + 1
			}
		}
	}
	parts = append(parts, strings.TrimSpace(body[start:]))
	return s[:i], parts
}

func (m *machine) guard(v any, typ string) any {
	return m.guardValue(v, typ, false)
}

// Only fresh parser-owned values may be updated in place. Normal guards
// can receive aliased values, so they still make defensive copies.
func (m *machine) guardOwnedJSON(v any, typ string) any {
	return m.guardValue(v, typ, true)
}

func (m *machine) guardValue(v any, typ string, owned bool) any {
	if typ == "Color" && m.preview {
		return canonicalColor(parseColor(v))
	}
	name, args := descriptor(typ)
	switch name {
	case "Any":
		return v
	case "None":
		if v == nil {
			return nil
		}
	case "Int":
		if _, ok := v.(*big.Int); ok {
			return v
		}
	case "Float":
		switch v.(type) {
		case *big.Int, float64:
			f := num(v)
			if !math.IsNaN(f) && !math.IsInf(f, 0) {
				if m.rules == 2 {
					return v
				}
				return f
			}
		}
	case "Bool":
		if _, ok := v.(bool); ok {
			return v
		}
	case "Text":
		if _, ok := v.(string); ok {
			return v
		}
	case "Option":
		if v == nil {
			return nil
		}
		return m.guardValue(v, args[0], owned)
	case "List":
		if a, ok := v.([]any); ok {
			out := a
			if !owned {
				out = make([]any, len(a))
			}
			for i, x := range a {
				out[i] = m.guardValue(x, args[0], owned)
			}
			return out
		}
	case "Dict":
		if o, ok := v.(*object); ok {
			out := newObject()
			for i, k := range o.keys {
				m.guard(k, args[0])
				out.set(k, m.guardValue(o.value(i), args[1], owned))
			}
			return out
		}
	default:
		if variants, isEnum := m.enums[name]; isEnum {
			if o, ok := v.(*object); ok {
				tagValue, _ := o.lookup("__tag")
				argsValue, _ := o.lookup("__args")
				tag, tok := tagValue.(string)
				rawArgs, aok := argsValue.([]any)
				if tok && aok {
					if vfields, exists := variants[tag]; exists && len(rawArgs) == len(vfields) {
						checked := make([]any, len(rawArgs))
						for i, f := range vfields {
							checked[i] = m.guardValue(rawArgs[i], f.Type, owned)
						}
						out := newObject()
						out.set("__tag", tag)
						out.set("__args", checked)
						return out
					}
				}
			}
		}
		fields, ok := m.records[name]
		if name == "Record" {
			ok = true
			for _, part := range args {
				k, t := descriptor(part)
				require(len(t) == 1, "invalid record field type")
				fields = append(fields, field{k, t[0]})
			}
		}
		if ok {
			if o, ok := v.(*object); ok {
				exact := len(o.keys) == len(fields)
				if exact {
					for i, f := range fields {
						if o.keys[i] != f.Name {
							exact = false
							break
						}
					}
				}
				if exact && (owned || (len(fields) > 0 && len(fields) <= 4)) {
					out := o
					if !owned {
						// Only the ordered schema is shared, not field values.
						// Clip capacity so a later extension cannot modify it.
						keys := o.keys[:len(o.keys):len(o.keys)]
						out = newTypedObject(keys)
					}
					for i, f := range fields {
						out.setTyped(i, m.guardValue(o.value(i), f.Type, owned))
					}
					return out
				}
				out := newObject()
				for _, f := range fields {
					x, exists := o.lookup(f.Name)
					if !exists && !strings.HasPrefix(f.Type, "Option[") {
						fail("E_TYPE: missing field %s", f.Name)
					}
					out.set(f.Name, m.guardValue(x, f.Type, owned))
				}
				return out
			}
		}
	}
	fail("E_TYPE: expected %s", typ)
	return nil
}
