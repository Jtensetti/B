package main

import (
	"encoding/json"
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode/utf8"
)

// decodeTypedJSON attempts a narrow, allocation-light decoder before the
// canonical JSON parser. The shortcuts handle scalar lists, record lists
// and nested documents. They never make a rejection decision.
func (m *machine) decodeTypedJSON(input, typ string) any {
	if typ == "List[Int]" {
		if values, ok := scanTypedJSONInts(input); ok {
			return values
		}
		return m.guardOwnedJSON(parseJSON(input), typ)
	}
	// Execution rules 2 intentionally keep the original Int representation
	// at a Float boundary. Leave that historical converter unchanged.
	if typ == "List[Float]" && m.rules != 2 {
		if values, ok := scanTypedJSONFloats(input); ok {
			return values
		}
		return m.guardOwnedJSON(parseJSON(input), typ)
	}
	if typ == "List[Text]" {
		if values, ok := scanTypedJSONTexts(input); ok {
			return values
		}
		return m.guardOwnedJSON(parseJSON(input), typ)
	}
	if doc, ok := m.scanTypedJSONDocument(input, typ); ok {
		return doc
	}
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

// Parse only ordinary finite numbers. Leave wide Ints, invalid input and
// non-finite floats to the canonical parser and its original diagnostic.
func scanTypedJSONFloats(input string) ([]any, bool) {
	p := orderedJSONCursor{rest: input}
	if !p.take('[') {
		return nil, false
	}
	values := []any{}
	if p.take(']') {
		return values, p.atEnd()
	}
	for {
		value, ok := p.float64()
		if !ok {
			return nil, false
		}
		values = append(values, value)
		if p.take(']') {
			return values, p.atEnd()
		}
		if !p.take(',') {
			return nil, false
		}
	}
}

// A plain integer array needs no JSON token objects or type-validation pass.
// Individual wide integers keep their exact value. Ambiguous syntax falls back.
func scanTypedJSONInts(input string) ([]any, bool) {
	p := orderedJSONCursor{rest: input}
	if !p.take('[') {
		return nil, false
	}
	values := []any{}
	if p.take(']') {
		return values, p.atEnd()
	}
	var integers typedJSONIntBlocks
	for {
		token, ok := p.intToken()
		if !ok {
			return nil, false
		}
		if value, err := strconv.ParseInt(token, 10, 64); err == nil {
			values = append(values, integers.next(value))
		} else {
			value, exact := new(big.Int).SetString(token, 10)
			if !exact {
				return nil, false
			}
			values = append(values, value)
		}
		if p.take(']') {
			return values, p.atEnd()
		}
		if !p.take(',') {
			return nil, false
		}
	}
}

// Large manifests often carry plain text paths. Reuse the scalar scanner,
// but detach strings so retaining one path never holds the whole input.
func scanTypedJSONTexts(input string) ([]any, bool) {
	p := orderedJSONCursor{rest: input}
	if !p.take('[') {
		return nil, false
	}
	values := []any{}
	if p.take(']') {
		return values, p.atEnd()
	}
	var text typedJSONTextReuse
	reserved := len(input) < typedJSONBlockThreshold
	for {
		value, ok := p.text()
		if !ok {
			return nil, false
		}
		values = append(values, text.boxed(value))
		if p.take(']') {
			return values, p.atEnd()
		}
		if !p.take(',') {
			return nil, false
		}
		if !reserved && len(input)-len(p.rest) >= typedJSONReserveAfter {
			if capacity := typedJSONEstimatedRows(len(values), len(input)-len(p.rest), len(p.rest)); capacity > cap(values) {
				larger := make([]any, len(values), capacity)
				copy(larger, values)
				values = larger
			}
			reserved = true
		}
	}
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

// Use the same type resolution for retained and streamed schemas.
// A record name in an archive must not shadow a builtin or an enum.
func (m *machine) typedRecordFields(name string) []field {
	switch name {
	case "Any", "None", "Int", "Float", "Bool", "Text", "Option", "List", "Dict", "Record":
		return nil
	case "Color":
		if m.preview {
			return nil
		}
	}
	if strings.ContainsRune(name, '[') {
		return nil
	}
	if _, isEnum := m.enums[name]; isEnum {
		return nil
	}
	return m.records[name]
}

func (m *machine) scanTypedJSONRecords(input, typ string) ([]any, string, bool) {
	base, args := descriptor(typ)
	if base != "List" || len(args) != 1 {
		return nil, "", false
	}
	fields := m.typedRecordFields(args[0])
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
	// A repeated field token includes its closing quote and colon. Only
	// remember bytes the JSON cursor has already parsed and checked here.
	// The cache lives on this call's stack; no key retains the input.
	type fieldToken struct {
		token string
		index int
	}
	var lastKey [32][2]fieldToken
	var blocks typedJSONRowBlocks
	var integers typedJSONIntBlocks
	useBlocks := len(input) >= typedJSONBlockThreshold && typedJSONBlockWidth(len(fields))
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
		// Medium arrays also benefit from blocks after a confirmed prefix.
		if len(rows) == 64 && typedJSONBlockWidth(len(fields)) {
			useBlocks = true
		}
		var obj *object
		if useBlocks {
			obj = blocks.newRow(keys)
		} else {
			obj = newTypedObject(keys)
		}
		var seen uint32
		for i, f := range fields {
			if i != 0 && !p.take(',') {
				return rows, rowStart, false
			}
			cached := &lastKey[i]
			var index int
			if cached[0].token != "" && strings.HasPrefix(p.rest, cached[0].token) {
				p.rest = p.rest[len(cached[0].token):]
				index = cached[0].index
			} else if cached[1].token != "" && strings.HasPrefix(p.rest, cached[1].token) {
				p.rest = p.rest[len(cached[1].token):]
				index = cached[1].index
			} else {
				start := p.rest
				key, ok := p.text()
				if !ok || !p.take(':') {
					return rows, rowStart, false
				}
				index = i
				if key != f.Name {
					index, ok = positions[key]
					if !ok {
						return rows, rowStart, false
					}
				}
				if size := len(start) - len(p.rest); size <= 128 {
					cached[1], cached[0] = cached[0], fieldToken{start[:size], index}
				}
			}
			f = fields[index]
			bit := uint32(1) << index
			if seen&bit != 0 {
				return rows, rowStart, false
			}
			seen |= bit
			switch f.Type {
			case "Int":
				start := p.rest
				value, ok := p.recordInt()
				if !ok {
					// The cursor advances past digits only for a valid
					// integer token. Keep wide values exact, without
					// sending the remaining records to the slower parser.
					token := strings.TrimLeft(start[:len(start)-len(p.rest)], " \t\r\n")
					wide, exact := new(big.Int).SetString(token, 10)
					if !exact {
						return rows, rowStart, false
					}
					obj.setTyped(index, wide)
					continue
				}
				if useBlocks {
					obj.setTyped(index, integers.next(value))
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
		// A smaller bounded reservation also avoids copying the row
		// index repeatedly for medium arrays. The later hint retains
		// the original large-array limit and validation threshold.
		if useBlocks && (len(rows) == 256 || len(rows) == typedJSONReserveAfter && len(p.rest) >= typedJSONBlockThreshold) {
			limit := typedJSONReserveLimit
			if len(rows) == 256 {
				limit = typedJSONReserveAfter
			}
			capacity := typedJSONEstimatedRows(len(rows), len(input)-len(p.rest), len(p.rest))
			rows = reserveTypedJSONRows(rows, min(capacity, limit))
		}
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

// Keep the simple allocator for small inputs. Only the large-input path
// trades a bounded retention tail for fewer row allocations.
const typedJSONBlockThreshold = 2 << 20
const typedJSONReserveAfter = 32 << 10
const typedJSONReserveLimit = 1 << 20

// Estimate only after the scanner already accepted a substantial prefix.
// This is an allocation hint: later rows can be arbitrarily wider or shorter.
// Bound speculation even when the remaining data is invalid or mostly space.
func typedJSONEstimatedRows(rows, used, remaining int) int {
	average := max(1, used/rows)
	more := min(typedJSONReserveLimit, remaining/average)
	return min(typedJSONReserveLimit, rows+more)
}

func reserveTypedJSONRows(rows []any, capacity int) []any {
	if capacity <= cap(rows)*2 {
		return rows
	}
	larger := make([]any, len(rows), capacity)
	copy(larger, rows)
	return larger
}

// Batch dense rows without ever pooling or overwriting a live record. The
// wide lane holds at most 19 thirteen-cell rows, below the existing small-lane
// bound of 64 four-cell rows retained by any surviving record.
func typedJSONBlockWidth(width int) bool {
	return width >= 1 && width <= 4 || width >= 11 && width <= 13
}

type typedJSONRowBlocks struct {
	one      typedJSONBlock[[1]any]
	two      typedJSONBlock[[2]any]
	three    typedJSONBlock[[3]any]
	four     typedJSONBlock[[4]any]
	thirteen typedJSONBlock[[13]any]
}

func (b *typedJSONRowBlocks) newRow(keys []string) *object {
	switch len(keys) {
	case 1:
		return b.one.next(keys, 64)
	case 2:
		return b.two.next(keys, 64)
	case 3:
		return b.three.next(keys, 64)
	case 0, 4: // Dictionaries start empty and can grow to four fields inline.
		return b.four.next(keys, 64)
	case 11, 12, 13:
		return b.thirteen.next(keys, 19)
	default:
		return newTypedObject(keys)
	}
}

type typedJSONBlock[T any] struct {
	remaining []inlineObject[T]
	size      int
}

func (b *typedJSONBlock[T]) next(keys []string, limit int) *object {
	if len(b.remaining) == 0 {
		b.size = min(limit, max(1, b.size*2))
		b.remaining = make([]inlineObject[T], b.size)
	}
	row := &b.remaining[0]
	b.remaining = b.remaining[1:]
	row.keys = keys
	row.storage = &row.cells
	return &row.object
}

// Integers are immutable VM values. Assign each parsed Int its own word
// and big.Int, but allocate both in bounded blocks rather than per value.
type typedJSONIntSlot struct {
	value big.Int
	word  [1]big.Word
}

type typedJSONIntBlocks struct {
	remaining []typedJSONIntSlot
	size      int
}

func (b *typedJSONIntBlocks) next(value int64) *big.Int {
	magnitude := uint64(value)
	if value < 0 {
		magnitude = 0 - magnitude
	}
	word := big.Word(magnitude)
	if uint64(word) != magnitude {
		return big.NewInt(value) // no reliance on a 64-bit Go word
	}
	if len(b.remaining) == 0 {
		b.size = min(64, max(1, b.size*2))
		b.remaining = make([]typedJSONIntSlot, b.size)
	}
	cell := &b.remaining[0]
	b.remaining = b.remaining[1:]
	cell.word[0] = word
	cell.value.SetBits(cell.word[:])
	if value < 0 {
		cell.value.Neg(&cell.value)
	}
	return &cell.value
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
		case c == '\\':
			return p.escapedText(i)
		case c < 0x20:
			return "", false
		}
	}
	return "", false
}

// Decode common JSON escapes without restarting the generic decoder. A first
// scan locates the closing quote and leaves Unicode escapes entirely to the
// canonical reader, without constructing a partial decoded string.
func (p *orderedJSONCursor) escapedText(start int) (string, bool) {
	unicodeEscape := false
	for i := start; i < len(p.rest); i++ {
		switch p.rest[i] {
		case '\\':
			i++
			if i == len(p.rest) {
				return "", false
			}
			unicodeEscape = unicodeEscape || p.rest[i] == 'u'
		case '"':
			if !unicodeEscape {
				if out, ok := simpleJSONEscapes(p.rest[:i], start); ok {
					p.rest = p.rest[i+1:]
					return out, true
				}
			}
			raw := make([]byte, i+2)
			raw[0] = '"'
			copy(raw[1:], p.rest[:i+1])
			var out string
			if err := json.Unmarshal(raw, &out); err != nil {
				return "", false
			}
			p.rest = p.rest[i+1:]
			return out, true
		}
	}
	return "", false
}

func simpleJSONEscapes(raw string, start int) (string, bool) {
	var small [96]byte
	out := append(small[:0], raw[:start]...)
	for i := start; i < len(raw); i++ {
		c := raw[i]
		switch {
		case c == '\\':
			i++
			switch raw[i] {
			case '"', '\\', '/':
				c = raw[i]
			case 'b':
				c = '\b'
			case 'f':
				c = '\f'
			case 'n':
				c = '\n'
			case 'r':
				c = '\r'
			case 't':
				c = '\t'
			default:
				return "", false
			}
		case c < 0x20:
			return "", false
		}
		out = append(out, c)
	}
	if !utf8.Valid(out) {
		return "", false
	}
	return string(out), true
}

// Up to eighteen decimal digits always fit, even with either sign.
// Decode these once. Consume longer tokens before signalling overflow
// so the caller can still parse the complete token as a big.Int.
func (p *orderedJSONCursor) recordInt() (int64, bool) {
	p.space()
	raw := p.rest
	first := 0
	if strings.HasPrefix(raw, "-") {
		first++
	}
	i := first
	var v int64
	for i < len(raw) && raw[i] >= '0' && raw[i] <= '9' {
		if i-first == 18 {
			if raw[first] == '0' {
				return 0, false
			}
			end := jsonDigits(raw, i)
			p.rest = raw[end:]
			if end-first > 19 {
				return 0, false
			}
			value, err := strconv.ParseInt(raw[:end], 10, 64)
			return value, err == nil
		}
		v = v*10 + int64(raw[i]-'0')
		i++
	}
	if i == first || i-first > 1 && raw[first] == '0' {
		return 0, false
	}
	p.rest = raw[i:]
	if first != 0 {
		return -v, true
	}
	return v, true
}

func (p *orderedJSONCursor) int64() (int64, bool) {
	token, ok := p.intToken()
	if !ok {
		return 0, false
	}
	value, err := strconv.ParseInt(token, 10, 64)
	return value, err == nil
}

func (p *orderedJSONCursor) intToken() (string, bool) {
	p.space()
	i := 0
	if strings.HasPrefix(p.rest, "-") {
		i++
	}
	first := i
	i = jsonDigits(p.rest, i)
	if i == first || i-first > 1 && p.rest[first] == '0' {
		return "", false
	}
	token := p.rest[:i]
	p.rest = p.rest[i:]
	return token, true
}

func (p *orderedJSONCursor) float64() (float64, bool) {
	p.space()
	raw := p.rest
	integer, ok := p.intToken()
	if !ok {
		return 0, false
	}
	i := len(integer)
	if i < len(raw) && raw[i] == '.' {
		first := i + 1
		i = jsonDigits(raw, first)
		if i == first {
			return 0, false
		}
	}
	if i < len(raw) && (raw[i] == 'e' || raw[i] == 'E') {
		first := i + 1
		if first < len(raw) && (raw[first] == '+' || raw[first] == '-') {
			first++
		}
		i = jsonDigits(raw, first)
		if i == first {
			return 0, false
		}
	}
	p.rest = raw[i:]
	if i == len(integer) {
		// In the canonical parser the token -0 is an Int, not a Float
		// with a negative sign bit as it would be in a direct ParseFloat.
		value, err := strconv.ParseInt(integer, 10, 64)
		return float64(value), err == nil
	}
	value, err := strconv.ParseFloat(raw[:i], 64)
	return value, err == nil && !math.IsInf(value, 0)
}

func jsonDigits(raw string, i int) int {
	for i < len(raw) && raw[i] >= '0' && raw[i] <= '9' {
		i++
	}
	return i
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
