package main

import (
	"bytes"
	"errors"
	"io"
	"unicode/utf8"
)

// previewTextReader keeps the fused log reducer bounded without changing the
// byte-oriented reader used by old archives or read_bytes.
const previewTextBlockSize = 32 << 10

type previewTextReader struct {
	source  io.Reader
	block   [previewTextBlockSize]byte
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
		// For the buffered reducer, validate and normalize in its destination
		// buffer directly. Smaller io.Reader callers keep the private buffer.
		block := r.block[:]
		direct := len(dst) >= previewTextBlockSize
		if direct {
			block = dst[:previewTextBlockSize]
		}
		copy(block, r.tail[:r.carried])
		n, err := r.source.Read(block[r.carried:])
		if n == 0 && err == nil {
			return 0, nil
		}
		end := n + r.carried
		r.carried = 0
		if end != 0 && err == nil && block[end-1] >= utf8.RuneSelf {
			lead := end - 1
			for lead > 0 && end-lead < utf8.UTFMax && !utf8.RuneStart(block[lead]) {
				lead--
			}
			if utf8.RuneStart(block[lead]) && !utf8.FullRune(block[lead:end]) {
				r.carried = copy(r.tail[:], block[lead:end])
				end = lead
			}
		}
		raw := block[:end]
		if !utf8.Valid(raw) {
			// A reader can return data and its terminal error together.
			// read_input reports an I/O failure before checking UTF-8.
			if err != nil && err != io.EOF {
				r.err = err
				return 0, err
			}
			r.err = errInputUTF8
			return 0, r.err
		}
		r.err = err
		if len(raw) == 0 {
			continue
		}
		r.pending = r.normalize(raw)
		if direct && len(r.pending) != 0 {
			n := len(r.pending)
			r.pending = nil
			return n, nil
		}
	}
	n := copy(dst, r.pending)
	r.pending = r.pending[n:]
	return n, nil
}

// Work in contiguous spans, not one append per byte of a CR-heavy block.
// The write position never runs ahead of the unconsumed source.
func (r *previewTextReader) normalize(raw []byte) []byte {
	if !r.skipLF && bytes.IndexByte(raw, '\r') == -1 {
		return raw
	}
	out := raw[:0]
	if r.skipLF {
		r.skipLF = false
		if raw[0] == '\n' {
			raw = raw[1:]
		}
	}
	for {
		index := bytes.IndexByte(raw, '\r')
		if index == -1 {
			return append(out, raw...)
		}
		out = append(out, raw[:index]...)
		out = append(out, '\n')
		raw = raw[index+1:]
		if len(raw) == 0 {
			r.skipLF = true
			return out
		}
		if raw[0] == '\n' {
			raw = raw[1:]
		}
	}
}
