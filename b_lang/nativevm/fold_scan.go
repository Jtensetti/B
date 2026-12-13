package main

import (
	"bytes"
	"unicode/utf8"
)

// The scanner owns only schema data. Cache the last column at each input
// position, never slices into a refillable input block.
type foldScanner struct {
	keys    [][]byte
	kinds   [32]byte
	order   [32]uint8
	columns map[string]uint8
}

func newFoldScanner(fields []field) *foldScanner {
	if len(fields) == 0 || len(fields) > 32 {
		return nil
	}
	p := &foldScanner{keys: make([][]byte, len(fields)), columns: make(map[string]uint8, len(fields))}
	for i, f := range fields {
		switch f.Type {
		case "Int", "Text", "Bool":
			p.kinds[i] = f.Type[0]
		default:
			return nil
		}
		if _, duplicate := p.columns[f.Name]; duplicate {
			return nil
		}
		// Exact key comparisons below also validate the JSON key. Leave
		// names that require an escape to the canonical decoder.
		if !utf8.ValidString(f.Name) {
			return nil
		}
		for j := 0; j < len(f.Name); j++ {
			if c := f.Name[j]; c < ' ' || c == '"' || c == '\\' {
				return nil
			}
		}
		p.columns[f.Name], p.order[i] = uint8(i), uint8(i)
		p.keys[i] = []byte(`"` + f.Name + `":`)
	}
	return p
}

func foldSpace(b []byte) []byte {
	for len(b) != 0 {
		switch b[0] {
		case ' ', '\n', '\r', '\t':
			b = b[1:]
		default:
			return b
		}
	}
	return b
}

// A different order or whitespace before the colon misses the prefix
// cache. Only known unescaped names can match the schema.
func (p *foldScanner) lookup(b []byte, pos int) (uint8, []byte) {
	if len(b) < 3 || b[0] != '"' {
		return 0, nil
	}
	end := bytes.IndexByte(b[1:], '"') + 1
	if end == 0 {
		return 0, nil
	}
	col, ok := p.columns[string(b[1:end])]
	rest := foldSpace(b[end+1:])
	if !ok || len(rest) == 0 || rest[0] != ':' {
		return 0, nil
	}
	p.order[pos] = col
	return col, rest[1:]
}

// Consume exactly one object through its closing brace. A zero result
// leaves row unspecified: retry the entire object with the ordinary reader.
// On success Text borrows b for this row only.
func (p *foldScanner) scan(b []byte, row *foldRow) int {
	if len(b) == 0 || b[0] != '{' {
		return 0
	}
	rest := b[1:]
	var seen uint32
	for pos := range p.keys {
		if pos != 0 {
			if len(rest) == 0 || rest[0] != ',' {
				return 0
			}
			rest = rest[1:]
		}
		rest = foldSpace(rest)
		col := p.order[pos]
		token := p.keys[col]
		if bytes.HasPrefix(rest, token) {
			rest = rest[len(token):]
		} else {
			col, rest = p.lookup(rest, pos)
			if rest == nil {
				return 0
			}
		}
		bit := uint32(1) << col
		if seen&bit != 0 {
			return 0
		}
		seen |= bit
		rest = foldSpace(rest)
		if len(rest) == 0 {
			return 0
		}
		switch p.kinds[col] {
		case 'I':
			n, used := foldInteger(rest)
			if used == 0 {
				return 0
			}
			row[col] = foldCell{n: n}
			rest = rest[used:]
		case 'T':
			if rest[0] != '"' {
				return 0
			}
			used := foldStringEnd(rest)
			if used == 0 {
				return 0
			}
			row[col] = foldCell{text: rest[1:used:used]}
			rest = rest[used+1:]
		case 'B':
			switch {
			case len(rest) >= 4 && string(rest[:4]) == "true":
				row[col] = foldCell{flag: true}
				rest = rest[4:]
			case len(rest) >= 5 && string(rest[:5]) == "false":
				row[col] = foldCell{}
				rest = rest[5:]
			default:
				return 0
			}
		}
		rest = foldSpace(rest)
	}
	if len(rest) == 0 || rest[0] != '}' {
		return 0
	}
	return len(b) - len(rest) + 1
}

// Nineteen digits always fit uint64. Validate the sign-specific bound
// before conversion. The caller requires a delimiter after each token.
func foldInteger(b []byte) (int64, int) {
	start := 0
	if b[0] == '-' {
		start++
	}
	i := start
	var n uint64
	for end := min(len(b), start+19); i < end; i++ {
		d := b[i] - '0'
		if d > 9 {
			break
		}
		n = n*10 + uint64(d)
	}
	if i == start || i > start+1 && b[start] == '0' {
		return 0, 0
	}
	if start != 0 {
		if n > 1<<63 {
			return 0, 0
		}
		return -int64(n), i
	}
	if n >= 1<<63 {
		return 0, 0
	}
	return int64(n), i
}

func foldStringEnd(b []byte) int {
	var high byte
	for i := 1; i < len(b); i++ {
		c := b[i]
		if c == '"' {
			if high >= utf8.RuneSelf && !utf8.Valid(b[1:i]) {
				return 0
			}
			return i
		}
		if c < ' ' || c == '\\' {
			return 0
		}
		high |= c
	}
	return 0
}
