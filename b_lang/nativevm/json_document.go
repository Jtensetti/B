package main

import (
	"math/big"
	"slices"
	"strings"
)

// Share one read plan across all rows in a document. Only exact
// schemas are eligible. The canonical reader still owns all diagnostics,
// including errors after a type mismatch or a duplicate key.
type documentType struct {
	kind   string
	item   *documentType
	keys   []string
	fields []*documentType
	text   *typedJSONTextReuse
}

func (m *machine) scanTypedJSONDocument(input, typ string) (any, bool) {
	if len(m.typedRecordFields(typ)) == 0 && !strings.HasPrefix(typ, "Dict[") &&
		!strings.HasPrefix(typ, "List[List[") && !strings.HasPrefix(typ, "List[Dict[") {
		return nil, false
	}
	budget := 256
	plan := m.documentPlan(typ, 16, &budget)
	if plan == nil {
		return nil, false
	}
	p := documentCursor{root: plan, size: len(input)}
	p.rest = input
	v, ok := p.read(plan)
	return v, ok && p.atEnd()
}

// Bound both recursive records and repeated expansion of a shared schema.
// Do not force descriptor validation for a field that may never be read.
func (m *machine) documentPlan(typ string, depth int, budget *int) *documentType {
	if depth == 0 || *budget == 0 || len(typ) > 1024 {
		return nil
	}
	*budget--
	switch typ {
	case "Int", "Bool":
		return &documentType{kind: typ}
	case "Text":
		return &documentType{kind: typ, text: new(typedJSONTextReuse)}
	}
	if inner, list := strings.CutPrefix(typ, "List["); list && strings.HasSuffix(inner, "]") {
		item := m.documentPlan(strings.TrimSpace(inner[:len(inner)-1]), depth-1, budget)
		if item == nil {
			return nil
		}
		return &documentType{kind: "List", item: item}
	}
	// Only text keys require no coercion. Apply the same depth and node
	// limits to dictionary values as to record fields and list elements.
	if strings.HasPrefix(typ, "Dict[") && strings.HasSuffix(typ, "]") {
		_, args := descriptor(typ)
		if len(args) != 2 || args[0] != "Text" {
			return nil
		}
		item := m.documentPlan(args[1], depth-1, budget)
		if item == nil {
			return nil
		}
		return &documentType{kind: "Dict", item: item, text: new(typedJSONTextReuse)}
	}
	fields := m.typedRecordFields(typ)
	if typ == "" || strings.ContainsAny(typ, "[],") || len(fields) == 0 || len(fields) > maxDenseFields {
		return nil
	}
	r := &documentType{kind: "Record", keys: make([]string, len(fields)), fields: make([]*documentType, len(fields))}
	for i, f := range fields {
		if slices.Contains(r.keys[:i], f.Name) {
			return nil
		}
		r.keys[i] = f.Name
		r.fields[i] = m.documentPlan(f.Type, depth-1, budget)
		if r.fields[i] == nil {
			return nil
		}
	}
	return r
}

type documentCursor struct {
	orderedJSONCursor
	root *documentType
	size int
	rows typedJSONRowBlocks
	ints typedJSONIntBlocks
	// Repeated small integers are common in nested lists. The integers
	// are immutable. Never share a list slot or retain a previous document.
	small    [128]*big.Int
	recent   [8]*big.Int
	scratch  []any
	intCells []any
}

// Pack short integer lists into disjoint spans. A surviving list must
// not retain unrelated strings, nested containers, or arbitrary-size Ints.
func (p *documentCursor) copyList(items []any, kind string) []any {
	if kind != "Int" {
		return slices.Clone(items)
	}
	for _, v := range items {
		if !v.(*big.Int).IsInt64() {
			return slices.Clone(items)
		}
	}
	n := len(items)
	if len(p.intCells) < n {
		block := slices.Grow([]any{}, 8*n)
		p.intCells = block[:cap(block)]
	}
	dst := p.intCells[:n:n]
	p.intCells = p.intCells[n:]
	copy(dst, items)
	return dst
}

// A scalar list of numbers or booleans has no quoted delimiters.
// Use a bounded lookahead as a capacity hint only. The reader still
// validates each value and the closing bracket.
func (p *documentCursor) reserveList(t *documentType, items []any) []any {
	var capacity int
	if t.item.kind == "Int" || t.item.kind == "Bool" {
		suffix, _, _ := strings.Cut(p.rest[:min(len(p.rest), 32<<10)], "]")
		capacity = len(items) + 1 + strings.Count(suffix, ",")
	} else if t == p.root && len(p.rest) >= 4<<10 {
		// Only a root list can use the size of the whole document.
		capacity = typedJSONEstimatedRows(len(items), p.size-len(p.rest), len(p.rest))
	}
	return reserveTypedJSONRows(items, min(capacity, 4096))
}

func (p *documentCursor) read(t *documentType) (any, bool) {
	switch t.kind {
	case "Int":
		start := p.rest
		if n, ok := p.recordInt(); ok {
			if n >= 0 && n < int64(len(p.small)) {
				if p.small[n] == nil {
					p.small[n] = big.NewInt(n)
				}
				return p.small[n], true
			}
			// Nearby fields often repeat a signed ID. Collisions evict
			// only the reference here, never a value held by a prior row.
			i := uint64(n) % uint64(len(p.recent))
			if v := p.recent[i]; v != nil && v.Int64() == n {
				return v, true
			}
			p.recent[i] = p.ints.next(n)
			return p.recent[i], true
		}
		// recordInt consumes a syntactically valid integer even on overflow.
		token := strings.TrimLeft(start[:len(start)-len(p.rest)], " \t\r\n")
		return new(big.Int).SetString(token, 10)
	case "Bool":
		return p.boolean()
	case "Text":
		s, ok := p.text()
		if !ok {
			return nil, false
		}
		return t.text.boxed(s), true
	case "List":
		if !p.take('[') {
			return nil, false
		}
		if p.take(']') {
			return emptyListValue, true
		}
		// A nested list cannot borrow its parent's in-progress cells.
		items := p.scratch[:0]
		p.scratch = nil
		reuse := items != nil
		for {
			x, ok := p.read(t.item)
			if !ok {
				return nil, false
			}
			items = append(items, x)
			if p.take(']') {
				// The first list owns its storage. Reuse starts with the next row.
				if !reuse {
					p.scratch = []any{}
				} else if cap(items) <= 32 {
					p.scratch = items
					items = p.copyList(items, t.item.kind)
				}
				return items, true
			}
			if !p.take(',') {
				return nil, false
			}
			if len(items) == 256 {
				items = p.reserveList(t, items)
			}
		}
	}
	if !p.take('{') {
		return nil, false
	}
	if t.kind == "Dict" {
		// Grow in the same inline cells as small records. These keys
		// belong to this dictionary alone. The fifth distinct key goes
		// through set, which promotes the row to an ordered map.
		dict := p.rows.newRow(nil)
		if p.take('}') {
			return dict, true
		}
		for {
			key, ok := p.text()
			if !ok || !p.take(':') {
				return nil, false
			}
			// A duplicate can erase an earlier type error. Leave the
			// complete document to the canonical reader in that case.
			if _, duplicate := dict.lookup(key); duplicate {
				return nil, false
			}
			value, ok := p.read(t.item)
			if !ok {
				return nil, false
			}
			key = t.text.boxed(key).(string)
			if i := len(dict.keys); i < 4 {
				dict.keys = append(dict.keys, key)
				dict.setTyped(i, value)
			} else {
				dict.set(key, value)
			}
			if p.take('}') {
				return dict, true
			}
			if !p.take(',') {
				return nil, false
			}
		}
	}
	row := p.rows.newRow(t.keys)
	var seen uint32
	for i, expected := range t.keys {
		if i != 0 && !p.take(',') {
			return nil, false
		}
		key, ok := p.text()
		if !ok || !p.take(':') {
			return nil, false
		}
		slot := i
		if key != expected {
			slot = slices.Index(t.keys, key)
		}
		if slot < 0 || seen&(1<<slot) != 0 {
			return nil, false
		}
		seen |= 1 << slot
		value, ok := p.read(t.fields[slot])
		if !ok {
			return nil, false
		}
		row.setTyped(slot, value)
	}
	return row, p.take('}')
}
