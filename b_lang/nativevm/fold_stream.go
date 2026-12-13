package main

import (
	"bytes"
	"encoding/json"
	"io"
	"math/big"
	"strings"
)

// Fold across a bounded window. The common path holds a borrowed row.
// Non-canonical layouts and exceptional values use the VM's JSON semantics,
// with memory then proportional to the largest element, not the array.
const foldWindow = 256 << 10

type foldSource struct {
	r       io.Reader
	preview bool
	escapes foldEscapes
	err     error
}

func (s *foldSource) Read(b []byte) (int, error) {
	if s.err != nil {
		return 0, s.err
	}
	n, err := s.r.Read(b)
	if s.preview {
		s.escapes.write(b[:n])
	}
	s.err = err
	return n, err
}

func (m *machine) readRecordFold(p *recordFold, typ string) {
	source := &foldSource{r: m.in, preview: m.preview}
	if m.preview {
		source.r = &previewTextReader{source: m.in}
	}
	// read_input observes the whole stream before interpreting any JSON.
	// In particular a late I/O error, invalid byte, or unpaired surrogate
	// outranks an earlier syntax error, which outranks a schema error.
	defer func() {
		if source.err == nil {
			_, _ = io.Copy(io.Discard, source)
		}
		if source.err == errInputUTF8 {
			if _, err := io.Copy(io.Discard, m.in); err != nil {
				fail("E_IO: %v", err)
			}
			fail("E_VALUE: invalid UTF-8 in read_input")
		}
		if source.err != nil && source.err != io.EOF {
			fail("E_IO: %v", source.err)
		}
		if m.preview && !source.escapes.valid() {
			fail("E_VALUE: Invalid JSON input: unpaired Unicode surrogate")
		}
	}()
	window := make([]byte, foldWindow)
	b := foldSpace(source.fill(window, nil))
	for len(b) == 0 && source.err == nil {
		b = foldSpace(source.fill(window, nil))
	}
	if len(b) == 0 || b[0] != '[' {
		// Non-list roots (including empty or broken syntax) keep the
		// ordinary decoder's exact error messages.
		d := foldDecoder("", b, source)
		value := jsonValue(d)
		foldJSONEnd(d)
		m.guardOwnedJSON(value, "List["+typ+"]")
		return
	}
	b = b[1:]
	for {
		b = foldSpace(b)
		if len(b) == 0 && source.err == nil {
			b = source.fill(window, b)
			continue
		}
		if len(b) > 0 && b[0] == ']' {
			b = b[1:]
			for {
				if len(foldSpace(b)) != 0 {
					fail("E_VALUE: trailing JSON data")
				}
				if source.err != nil {
					return
				}
				b = source.fill(window, nil)
			}
		}
		item := b
		if p.count != 0 {
			if len(b) == 0 || b[0] != ',' {
				break
			}
			item = foldSpace(b[1:])
		}
		n := p.scanner.scan(item, &p.row)
		if n != 0 {
			p.accept()
			b = item[n:]
			continue
		}
		// A record crossing the window is retried once with its delimiter.
		// Never re-read previously accepted rows, even on a bad final row.
		if len(b) < len(window) && source.err == nil {
			b = source.fill(window, b)
			continue
		}
		break
	}
	m.foldJSONTail(p, typ, b, source)
}

func (s *foldSource) fill(window, tail []byte) []byte {
	n := copy(window, tail)
	for n < len(window) && s.err == nil {
		k, _ := s.Read(window[n:])
		n += k
	}
	return window[:n]
}

func foldDecoder(prefix string, tail []byte, r io.Reader) *json.Decoder {
	d := json.NewDecoder(io.MultiReader(strings.NewReader(prefix), bytes.NewReader(tail), r))
	d.UseNumber()
	return d
}
func foldJSONEnd(d *json.Decoder) {
	if _, err := d.Token(); err != io.EOF {
		fail("E_VALUE: trailing JSON data")
	}
}

// Recreate the decoder state just after '[' or a completed element. The
// next separator is still in tail. A placeholder is never folded or counted.
func (m *machine) foldJSONTail(p *recordFold, typ string, tail []byte, source io.Reader) {
	prefix := "["
	if p.count != 0 {
		prefix = "[true"
	}
	d := foldDecoder(prefix, tail, source)
	_, _ = d.Token()
	if p.count != 0 {
		_, _ = d.Token()
	}
	var invalid *fault
	for d.More() {
		v := jsonValue(d)
		if invalid == nil {
			invalid = m.foldGuard(p, typ, v)
		}
	}
	if _, err := d.Token(); err != nil {
		fail("E_VALUE: %v", err)
	}
	foldJSONEnd(d)
	if invalid != nil {
		panic(*invalid)
	}
}

func (m *machine) foldGuard(p *recordFold, typ string, v any) (invalid *fault) {
	defer func() {
		if cause := recover(); cause != nil {
			f, ok := cause.(fault)
			if !ok {
				panic(cause)
			}
			invalid = &f
		}
	}()
	obj, ok := m.guardOwnedJSON(v, typ).(*object)
	if !ok {
		fail("E_TYPE: expected %s", typ)
	}
	for i := range p.scanner.keys {
		switch x := obj.value(i).(type) {
		case string:
			p.row[i] = foldCell{text: []byte(x)}
		case bool:
			p.row[i] = foldCell{flag: x}
		case *big.Int:
			if x.IsInt64() {
				p.row[i] = foldCell{n: x.Int64()}
			} else {
				p.row[i] = foldCell{wide: x}
			}
		default:
			fail("E_TYPE: expected %s", typ)
		}
	}
	p.accept()
	return nil
}
