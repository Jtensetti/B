package main

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"math/big"
	"slices"
	"strconv"
	"strings"
	"unicode"
)

// An object keeps insertion order. Its storage is either a dictionary,
// or a pointer to inline cells. Using one slot for these mutually
// exclusive cases keeps the size of small JSON row blocks unchanged.
type object struct {
	keys    []string
	storage any // map[string]any or *[N]any
}

type inlineObject[T any] struct {
	object
	cells T
}

type smallObject = inlineObject[[4]any]

// Storing a slice in an interface boxes its header separately from both
// the object and the backing array. Point into the row itself instead.
func newInlineObject[T any](keys []string) *object {
	row := &inlineObject[T]{}
	row.keys, row.storage = keys, &row.cells
	return &row.object
}

// Keep linear field searches bounded, as in the typed JSON scanner.
const maxDenseFields = 32

func newTypedObject(keys []string) *object {
	// A later extension must not write through the shared schema.
	keys = keys[:len(keys):len(keys)]
	if len(keys) > maxDenseFields {
		return &object{keys: keys, storage: make(map[string]any, len(keys))}
	}
	// Pair neighboring widths to keep padding bounded. Only the logical
	// field count is visible to readers, copies and extensions.
	switch len(keys) {
	case 0, 1, 2, 3, 4:
		return newInlineObject[[4]any](keys)
	case 5, 6:
		return newInlineObject[[6]any](keys)
	case 7, 8:
		return newInlineObject[[8]any](keys)
	case 9, 10:
		return newInlineObject[[10]any](keys)
	case 11, 12:
		return newInlineObject[[12]any](keys)
	case 13:
		return newInlineObject[[13]any](keys)
	case 14, 15:
		return newInlineObject[[15]any](keys)
	case 16, 17:
		return newInlineObject[[17]any](keys)
	case 18, 19:
		return newInlineObject[[19]any](keys)
	case 20, 21:
		return newInlineObject[[21]any](keys)
	case 22, 23:
		return newInlineObject[[23]any](keys)
	case 24, 25:
		return newInlineObject[[25]any](keys)
	case 26, 27:
		return newInlineObject[[27]any](keys)
	case 28, 29:
		return newInlineObject[[29]any](keys)
	case 30, 31, 32:
		return newInlineObject[[32]any](keys)
	}
	panic("missing dense record width")
}

func (o *object) slots() []any {
	n := len(o.keys)
	switch cells := o.storage.(type) {
	case *[4]any:
		return cells[:n:n]
	case *[6]any:
		return cells[:n:n]
	case *[8]any:
		return cells[:n:n]
	case *[10]any:
		return cells[:n:n]
	case *[12]any:
		return cells[:n:n]
	case *[13]any:
		return cells[:n:n]
	case *[15]any:
		return cells[:n:n]
	case *[17]any:
		return cells[:n:n]
	case *[19]any:
		return cells[:n:n]
	case *[21]any:
		return cells[:n:n]
	case *[23]any:
		return cells[:n:n]
	case *[25]any:
		return cells[:n:n]
	case *[27]any:
		return cells[:n:n]
	case *[29]any:
		return cells[:n:n]
	case *[32]any:
		return cells[:n:n]
	}
	return nil
}

func (o *object) lookup(k string) (any, bool) {
	if data, ok := o.storage.(map[string]any); ok {
		v, found := data[k]
		return v, found
	}
	if i := slices.Index(o.keys, k); i >= 0 {
		return o.slots()[i], true
	}
	return nil, false
}

func (o *object) value(i int) any {
	if data, ok := o.storage.(map[string]any); ok {
		return data[o.keys[i]]
	}
	return o.slots()[i]
}

func (o *object) setTyped(i int, v any) {
	if data, ok := o.storage.(map[string]any); ok {
		data[o.keys[i]] = v
	} else {
		o.slots()[i] = v
	}
}

func newObject() *object { return &object{storage: map[string]any{}} }

func (o *object) set(k string, v any) {
	data, mapped := o.storage.(map[string]any)
	if !mapped {
		cells := o.slots()
		if i := slices.Index(o.keys, k); i >= 0 {
			cells[i] = v
			return
		}
		// Only adding a field needs a new, open layout.
		data = make(map[string]any, len(o.keys)+1)
		for i, key := range o.keys {
			data[key] = cells[i]
		}
		clear(cells) // an inline row can outlive a later replacement in the map
		o.storage = data
	}
	if _, ok := data[k]; !ok {
		o.keys = append(o.keys, k)
	}
	data[k] = v
}

func (o *object) copy() *object {
	if cells := o.slots(); cells != nil {
		v := newTypedObject(o.keys)
		copy(v.slots(), cells)
		return v
	}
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
		if x != nil && x.IsInt64() {
			return strconv.FormatInt(x.Int64(), 10)
		}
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
		top := out.Len() == 0
		out.WriteByte('[')
		for i, value := range x {
			// Estimate a large, top-level record array from its actual prefix.
			// Bound both the per-item estimate and the speculative allocation.
			if top && i == 16 && len(x) >= 128 && out.Cap() < 64<<10 {
				if _, row := value.(*object); row {
					width := min(out.Len()/16, 512)
					out.Grow(min(len(x)-i, (4<<20)/width) * width)
				}
			}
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

// Named record definitions are fixed for the lifetime of a machine.
// A projection may share the ordered keys, but each row owns its cells.
// Anonymous and repeated labels keep the dictionary semantics.
func (m *machine) projectedRecord(name string, fields []field) *object {
	if name == "Record" || len(fields) == 0 || len(fields) > maxDenseFields {
		return newObject()
	}
	keys, seen := m.recordKeys[name]
	if !seen {
		if m.recordKeys == nil {
			m.recordKeys = map[string][]string{}
		}
		keys = make([]string, len(fields))
		for i, f := range fields {
			if slices.Contains(keys[:i], f.Name) {
				keys = nil
				break
			}
			keys[i] = f.Name
		}
		m.recordKeys[name] = keys
	}
	if keys == nil {
		return newObject()
	}
	return newTypedObject(keys)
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
				if exact && (owned || (len(fields) > 0 && len(fields) <= maxDenseFields)) {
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
				out := m.projectedRecord(name, fields)
				cells := out.slots()
				for i, f := range fields {
					x, exists := o.lookup(f.Name)
					if !exists && !strings.HasPrefix(f.Type, "Option[") {
						fail("E_TYPE: missing field %s", f.Name)
					}
					value := m.guardValue(x, f.Type, owned)
					if cells != nil {
						cells[i] = value
					} else {
						out.set(f.Name, value)
					}
				}
				return out
			}
		}
	}
	fail("E_TYPE: expected %s", typ)
	return nil
}
