package main

import (
	"bytes"
	"errors"
	"io"
	"unicode/utf8"
)

// previewTextReader keeps the fused log reducer bounded without changing the
// byte-oriented reader used by old archives or read_bytes.
type previewTextReader struct {
	source  io.Reader
	block   [32 << 10]byte
	tail    [utf8.UTFMax]byte
	pending []byte
	carried int
	skipLF  bool
	err     error
}

var errInputUTF8 = errors.New("invalid UTF-8 in read_input")

func (r *previewTextReader) Read(dst []byte) (int, error) {
	if len(dst) == 0 {
		return 0, nil
	}
	for len(r.pending) == 0 {
		if r.err != nil {
			return 0, r.err
		}
		copy(r.block[:], r.tail[:r.carried])
		n, err := r.source.Read(r.block[r.carried:])
		if n == 0 && err == nil {
			return 0, nil
		}
		end := n + r.carried
		r.carried = 0
		if end != 0 && err == nil && r.block[end-1] >= utf8.RuneSelf {
			lead := end - 1
			for lead > 0 && end-lead < utf8.UTFMax && !utf8.RuneStart(r.block[lead]) {
				lead--
			}
			if utf8.RuneStart(r.block[lead]) && !utf8.FullRune(r.block[lead:end]) {
				r.carried = copy(r.tail[:], r.block[lead:end])
				end = lead
			}
		}
		raw := r.block[:end]
		if !utf8.Valid(raw) {
			r.err = errInputUTF8
			return 0, r.err
		}
		r.err = err
		if len(raw) == 0 {
			continue
		}
		if !r.skipLF && bytes.IndexByte(raw, '\r') == -1 {
			r.pending = raw
		} else {
			out := raw[:0]
			for _, b := range raw {
				if r.skipLF {
					r.skipLF = false
					if b == '\n' {
						continue
					}
				}
				if b == '\r' {
					r.skipLF = true
					b = '\n'
				}
				out = append(out, b)
			}
			r.pending = out
		}
	}
	n := copy(dst, r.pending)
	r.pending = r.pending[n:]
	return n, nil
}
