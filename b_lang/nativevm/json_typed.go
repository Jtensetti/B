package main

import (
	"math/big"
	"math/bits"
	"strconv"
	"strings"
	"unicode/utf8"
)

// decodeTypedJSON attempts a narrow, allocation-light decoder before the
// canonical JSON parser. The shortcut handles only lists of records
// of Int (within int64), Bool, and unescaped Text. It never makes a rejection decision.
func (m *machine) decodeTypedJSON(input, typ string) any {
	rows, suffix, ok := m.scanTypedJSONRecords(input, typ)
	if ok {
		return rows
	}
	if len(rows) != 0 && suffix != "" {
		// The previous rows were already validated. Parse the remaining
		// array from its next element instead of rebuilding that prefix.
		if rest, valid := m.tryCanonicalJSONSuffix(suffix, typ); valid {
			return append(rows, rest...)
		}
		// Report errors against the original input, not a rewritten suffix.
	}
	return m.guardOwnedJSON(parseJSON(input), typ)
}

func (m *machine) tryCanonicalJSONSuffix(suffix, typ string) (rows []any, ok bool) {
	defer func() {
		if p := recover(); p != nil {
			if _, expected := p.(fault); !expected {
				panic(p)
			}
			rows, ok = nil, false
		}
	}()
	rows = m.guardOwnedJSON(parseJSON("["+suffix), typ).([]any)
	// An empty suffix would turn an original trailing comma into [].
	return rows, len(rows) != 0
}

func (m *machine) scanTypedJSONRecords(input, typ string) ([]any, string, bool) {
	base, args := descriptor(typ)
	if base != "List" || len(args) != 1 {
		return nil, "", false
	}
	name := args[0]
	switch name {
	case "Any", "None", "Int", "Float", "Bool", "Text", "Option", "List", "Dict", "Record":
		return nil, "", false
	}
	if strings.ContainsRune(name, '[') {
		return nil, "", false
	}
	if _, isEnum := m.enums[name]; isEnum {
		return nil, "", false
	}
	fields := m.records[name]
	if len(fields) == 0 || len(fields) > 32 {
		return nil, "", false
	}
	// The shared key order is read-only. Appends by object.set must allocate
	// separate storage, which is enforced by len(keys) == cap(keys).
	keys := make([]string, len(fields))
	positions := make(map[string]int, len(fields))
	for i, field := range fields {
		if field.Type != "Int" && field.Type != "Text" && field.Type != "Bool" {
			return nil, "", false
		}
		if _, duplicate := positions[field.Name]; duplicate {
			return nil, "", false
		}
		positions[field.Name] = i
		keys[i] = field.Name
	}
	p := orderedJSONCursor{rest: input}
	if !p.take('[') {
		return nil, "", false
	}
	rows := []any{}
	var reuseText [32]typedJSONTextReuse
	var integers typedJSONIntegers
	pairIntegers := bits.UintSize == 64 && len(input) >= 128<<10
	if p.take(']') {
		return rows, "", p.atEnd()
	}
	for {
		rowStart := p.rest
		if !p.take('{') {
			return rows, rowStart, false
		}
		// As in the canonical typed guard, object order follows the schema
		// rather than the input. Reject duplicates here by falling back.
		obj := newTypedObject(keys)
		var seen uint32
		for i, f := range fields {
			if i != 0 && !p.take(',') {
				return rows, rowStart, false
			}
			key, ok := p.text()
			if !ok || !p.take(':') {
				return rows, rowStart, false
			}
			index := i
			if key != f.Name {
				index, ok = positions[key]
				if !ok {
					return rows, rowStart, false
				}
				f = fields[index]
			}
			bit := uint32(1) << index
			if seen&bit != 0 {
				return rows, rowStart, false
			}
			seen |= bit
			switch f.Type {
			case "Int":
				value, ok := p.int64()
				if !ok {
					return rows, rowStart, false
				}
				if pairIntegers {
					obj.setTyped(index, integers.box(value))
				} else {
					obj.setTyped(index, big.NewInt(value))
				}
			case "Text":
				value, ok := p.text()
				if !ok {
					return rows, rowStart, false
				}
				obj.setTyped(index, reuseText[index].boxed(value))
			case "Bool":
				value, ok := p.boolean()
				if !ok {
					return rows, rowStart, false
				}
				obj.setTyped(index, value)
			}
		}
		if !p.take('}') {
			return rows, rowStart, false
		}
		rows = append(rows, obj)
		if p.take(']') {
			if !p.atEnd() {
				return nil, "", false
			}
			return rows, "", true
		}
		if !p.take(',') {
			return nil, "", false
		}
	}
}

// Keep each big.Int and its one-word magnitude together. Groups are small
// so retaining one parsed value never keeps the input or an entire array alive.
const typedJSONIntBlock = 32

type typedJSONIntSlot struct {
	value big.Int
	word  [1]big.Word
}

type typedJSONIntegers struct {
	current *[typedJSONIntBlock]typedJSONIntSlot
	used    int
}

func (p *typedJSONIntegers) box(value int64) *big.Int {
	if p.current == nil || p.used == typedJSONIntBlock {
		p.current, p.used = new([typedJSONIntBlock]typedJSONIntSlot), 0
	}
	slot := &p.current[p.used]
	p.used++
	if value != 0 {
		magnitude := uint64(value)
		if value < 0 {
			magnitude = -magnitude
		}
		slot.word[0] = big.Word(magnitude)
		slot.value.SetBits(slot.word[:])
		if value < 0 {
			slot.value.Neg(&slot.value)
		}
	}
	return &slot.value
}

// Short repeated category fields share their detached immutable string.
// Four slots per field bound the work and don't retain the input buffer.
// High-cardinality fields go straight to Clone after 16 consecutive misses.
type typedJSONTextReuse struct {
	values [4]string
	boxes  [4]any
	next   uint8
	misses uint8
}

func (r *typedJSONTextReuse) boxed(value string) any {
	if value == "" {
		return ""
	}
	if len(value) > 64 || r.misses >= 16 {
		return strings.Clone(value)
	}
	for i, existing := range r.values {
		if existing == value {
			r.misses = 0
			return r.boxes[i]
		}
	}
	out := strings.Clone(value)
	var boxed any = out
	r.values[r.next], r.boxes[r.next] = out, boxed
	r.next = (r.next + 1) % uint8(len(r.values))
	r.misses++
	return boxed
}

type orderedJSONCursor struct{ rest string }

func (p *orderedJSONCursor) space() {
	i := 0
	for i < len(p.rest) {
		switch p.rest[i] {
		case ' ', '\t', '\r', '\n':
			i++
		default:
			p.rest = p.rest[i:]
			return
		}
	}
	p.rest = p.rest[i:]
}

func (p *orderedJSONCursor) take(c byte) bool {
	p.space()
	if len(p.rest) == 0 || p.rest[0] != c {
		return false
	}
	p.rest = p.rest[1:]
	return true
}
func (p *orderedJSONCursor) atEnd() bool {
	p.space()
	return p.rest == ""
}
func (p *orderedJSONCursor) text() (string, bool) {
	if !p.take('"') {
		return "", false
	}
	for i := 0; i < len(p.rest); i++ {
		switch c := p.rest[i]; {
		case c == '"':
			out := p.rest[:i]
			p.rest = p.rest[i+1:]
			return out, utf8.ValidString(out)
		case c == '\\' || c < 0x20:
			return "", false
		}
	}
	return "", false
}
func (p *orderedJSONCursor) int64() (int64, bool) {
	p.space()
	i := 0
	if strings.HasPrefix(p.rest, "-") {
		i++
	}
	first := i
	for i < len(p.rest) && p.rest[i] >= '0' && p.rest[i] <= '9' {
		i++
	}
	if i == first || i-first > 1 && p.rest[first] == '0' {
		return 0, false
	}
	value, err := strconv.ParseInt(p.rest[:i], 10, 64)
	p.rest = p.rest[i:]
	return value, err == nil
}

func (p *orderedJSONCursor) boolean() (bool, bool) {
	p.space()
	if strings.HasPrefix(p.rest, "true") {
		p.rest = p.rest[len("true"):]
		return true, true
	}
	if strings.HasPrefix(p.rest, "false") {
		p.rest = p.rest[len("false"):]
		return false, true
	}
	return false, false
}
