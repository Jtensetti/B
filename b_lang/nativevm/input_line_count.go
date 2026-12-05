package main

import (
	"bufio"
	"io"
	"unicode/utf8"
)

// Count the same runes as TrimRight(ReadString('\n'), "\r\n") without
// retaining a potentially large line. Later next_line calls see the same input.
func countLineRunes(input *bufio.Reader) int {
	var boundary [2 * utf8.UTFMax]byte
	pending, count, trailingCR := 0, 0, 0
	for {
		part, err := input.ReadSlice('\n')
		more := err == bufio.ErrBufferFull
		switch err {
		case nil:
			part = part[:len(part)-1]
		case io.EOF, bufio.ErrBufferFull:
		default:
			fail("E_IO: %v", err)
		}

		// Track CRs on the original bytes, including a run across buffers.
		i := len(part)
		for i > 0 && part[i-1] == '\r' {
			i--
		}
		if i > 0 {
			trailingCR = len(part) - i
		} else {
			trailingCR += len(part)
		}

		if pending != 0 {
			// A full Reader fragment is at least 16 bytes, enough to resolve
			// every incomplete rune in the small carry from the previous one.
			n := copy(boundary[pending:], part[:min(len(part), utf8.UTFMax)])
			have := boundary[:pending+n]
			consumed := 0
			for consumed < pending {
				_, width := utf8.DecodeRune(have[consumed:])
				consumed += width
				count++
			}
			part = part[consumed-pending:]
			pending = 0
		}
		if more {
			for i := len(part) - 1; i >= max(0, len(part)-utf8.UTFMax+1); i-- {
				if utf8.RuneStart(part[i]) {
					if !utf8.FullRune(part[i:]) {
						pending = copy(boundary[:], part[i:])
						part = part[:i]
					}
					break
				}
			}
		}
		count += utf8.RuneCount(part)
		if !more {
			return count - trailingCR
		}
	}
}
