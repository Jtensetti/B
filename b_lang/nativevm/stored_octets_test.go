package main

import (
	"bufio"
	"bytes"
	"math/big"
	"testing"
)

func TestStoredOctetsBinding(t *testing.T) {
	for _, op := range []string{"core", "builtin"} {
		for _, data := range [][]byte{{}, {0, 255, 13, 10, 128}} {
			m := &machine{preview: true, in: bufio.NewReader(bytes.NewReader(data))}
			s := (&scope{}).child()
			read := &expr{Op: op, Type: "List[Int]", Value: "stdin_bytes"}
			source := &expr{Op: "name", Type: read.Type, Value: "data"}
			xs := m.binding(&expr{Op: "guard", Type: read.Type, Operands: []*expr{read}}, s).(*storedOctets)
			s.values["data"] = xs
			s.values["alias"] = m.binding(source, s)
			if s.raw("alias") != xs || !bytes.Equal(xs.raw, data) || len(m.eval(read, s).([]any)) != 0 {
				t.Fatal("alias or eager input consumption")
			}
			length := &expr{Op: op, Type: "Int", Value: "len", Operands: []*expr{source}}
			if !equal(m.eval(length, s), integer(len(data))) {
				t.Fatal("length")
			}
			for i := -7; i <= 7; i++ {
				idx := &expr{Op: "index", Operands: []*expr{source, {Op: "literal", Value: integer(i)}}}
				got := m.eval(idx, s)
				j := i
				if j < 0 {
					j += len(data)
				}
				if j < 0 || j >= len(data) {
					if got != nil {
						t.Fatal("out-of-range", i, got)
					}
				} else if got.(*big.Int).Int64() != int64(data[j]) {
					t.Fatal("index", i, got)
				}
			}
			shadow := s.child()
			shadow.values["data"] = nil
			if m.storedByteName(source, shadow) != nil || xs.boxed != nil {
				t.Fatal("shadowing or premature boxing")
			}
			if !equal(s.get("alias"), inputOctets(data)) || xs.raw != nil || !equal(s.get("data"), inputOctets(data)) {
				t.Fatal("shared snapshot")
			}
		}
	}
}

func TestStoredOctetsFallback(t *testing.T) {
	for _, preview := range []bool{false, true} {
		m := &machine{preview: preview, in: bufio.NewReader(bytes.NewReader([]byte{9}))}
		work := 1
		if preview {
			m.work = &work
		}
		read := &expr{Op: "core", Type: "List[Int]", Value: "stdin_bytes"}
		if _, ok := m.binding(read, (&scope{}).child()).([]any); !ok || preview && work != 0 {
			t.Fatal("edition or work accounting")
		}
	}
}
