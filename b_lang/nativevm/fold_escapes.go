package main

import "bytes"

// foldEscapes is the incremental equivalent of jsonScalarEscapes.
// The JSON parser handles invalid syntax. We only reject lone surrogates.
type foldEscapes struct {
	code    uint16
	matched uint8 // bytes matched in the current \uXXXX escape
	wantLow bool
	failed  bool
}

func (s *foldEscapes) write(p []byte) {
	for len(p) > 0 && !s.failed {
		switch s.matched {
		case 0:
			if s.wantLow {
				// The second half of a pair must follow immediately.
				if p[0] != '\\' {
					s.failed = true
					return
				}
			} else {
				i := bytes.IndexByte(p, '\\')
				if i < 0 {
					return
				}
				p = p[i:]
			}
			s.matched = 1
			p = p[1:]
		case 1:
			// A backslash followed by another backslash consumes both.
			if p[0] == 'u' {
				s.matched = 2
				s.code = 0
			} else {
				s.matched = 0
				s.failed = s.wantLow
			}
			p = p[1:]
		default:
			c := p[0]
			var digit byte
			switch {
			case '0' <= c && c <= '9':
				digit = c - '0'
			case 'a' <= c && c <= 'f':
				digit = c - 'a' + 10
			case 'A' <= c && c <= 'F':
				digit = c - 'A' + 10
			default:
				// A malformed escape can contain the next backslash.
				// Scan this byte again instead of skipping that escape.
				s.matched = 0
				s.failed = s.wantLow
				continue
			}
			s.code = s.code<<4 | uint16(digit)
			p = p[1:]
			s.matched++
			if s.matched == 6 {
				low := s.code >= 0xDC00 && s.code <= 0xDFFF
				s.failed = low != s.wantLow
				s.wantLow = s.code >= 0xD800 && s.code <= 0xDBFF
				s.matched = 0
			}
		}
	}
}

// An incomplete escape is a syntax error, not a surrogate error, unless
// a complete high surrogate has already committed us to a low one.
func (s *foldEscapes) valid() bool {
	return !s.failed && !s.wantLow
}
