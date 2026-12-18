package main

import (
	"bufio"
	"bytes"
	"io"
	"math/big"
	"os"
	"strings"
)

const maxInputCapacityHint = 64 << 20

func inputCapacityHint(input *bufio.Reader, source io.Reader) (hint int, pipe bool) {
	return boundedInputCapacityHint(input, source, maxInputCapacityHint)
}

func boundedInputCapacityHint(input *bufio.Reader, source io.Reader, ceiling int64) (hint int, pipe bool) {
	hint, pipe, _ = inputReadPlan(input, source, ceiling)
	return
}

func inputReadPlan(input *bufio.Reader, source io.Reader, ceiling int64) (hint int, pipe, oversized bool) {
	var remaining int64
	switch src := source.(type) {
	case *bytes.Reader:
		remaining = int64(src.Len())
	case *strings.Reader:
		remaining = int64(src.Len())
	case *bytes.Buffer:
		remaining = int64(src.Len())
	case *os.File:
		info, err := src.Stat()
		if err != nil {
			return 0, false, false
		}
		if info.Mode()&os.ModeNamedPipe != 0 {
			return 0, true, false
		}
		if !info.Mode().IsRegular() {
			return 0, false, false
		}
		pos, err := src.Seek(0, io.SeekCurrent)
		if err != nil || pos < 0 || pos > info.Size() {
			return 0, false, false
		}
		remaining = info.Size() - pos
	default:
		return 0, false, false
	}
	buffered := int64(input.Buffered())
	// Include bytes already pulled into bufio by a previous line read.
	// The plan is an allocation hint, never a length limit.
	if remaining > ceiling || buffered > ceiling-remaining {
		return 0, false, true
	}
	size := remaining + buffered
	if size >= 128<<10 {
		return int(size), false, false
	}
	return 0, false, false
}

func readProgramInput(input *bufio.Reader, source io.Reader) ([]byte, error) {
	hint, pipe := inputCapacityHint(input, source)
	return readProgramBytes(input, hint, pipe)
}

func readProgramBytes(input *bufio.Reader, hint int, pipe bool) ([]byte, error) {
	if pipe {
		return readChunkedInput(input)
	}
	if hint != 0 {
		var out bytes.Buffer
		out.Grow(hint + bytes.MinRead)
		_, err := out.ReadFrom(input)
		return out.Bytes(), err
	}
	return io.ReadAll(input)
}

// Reserve once for known remainders and build Text without a second copy.
func readProgramText(input *bufio.Reader, source io.Reader) (string, error) {
	hint, pipe, oversized := inputReadPlan(input, source, maxInputCapacityHint)
	if pipe || oversized {
		return readChunkedTextInput(input)
	}
	if hint > 0 {
		var out strings.Builder
		out.Grow(hint)
		_, err := io.Copy(&out, input)
		return out.String(), err
	}
	raw, err := io.ReadAll(input)
	return string(raw), err
}

func readChunkedInput(input io.Reader) ([]byte, error) {
	blocks, tail, total, err := readInputBlocks(input)
	if len(blocks) == 0 {
		return tail, err
	}
	raw := make([]byte, total)
	offset := 0
	for _, block := range blocks {
		offset += copy(raw[offset:], block)
	}
	copy(raw[offset:], tail)
	return raw, err
}

func readChunkedTextInput(input io.Reader) (string, error) {
	blocks, tail, total, err := readInputBlocks(input)
	if len(blocks) == 0 {
		return string(tail), err
	}
	// Join directly into the Text representation, not a byte slice that
	// would have to be copied again to produce the string.
	var out strings.Builder
	out.Grow(total)
	for _, block := range blocks {
		out.Write(block)
	}
	out.Write(tail)
	return out.String(), err
}

// Drain a stream in independently sized blocks. Earlier bytes are never
// recopied during growth; the caller performs one join for the needed type.
func readInputBlocks(input io.Reader) ([][]byte, []byte, int, error) {
	const maxBlock = 256 << 10
	var blocks [][]byte
	block := make([]byte, 4096)
	used, total := 0, 0
	for {
		n, err := input.Read(block[used:])
		used += n
		if err != nil {
			if err == io.EOF {
				err = nil
			}
			return blocks, block[:used], total + used, err
		}
		if used == len(block) {
			total += used
			blocks = append(blocks, block)
			block = make([]byte, min(2*used, maxBlock))
			used = 0
		}
	}
}

// Bee Int values are immutable; the at most 256 boxed values can be
// shared within this list. Each list still owns its element slots.
func inputOctets(raw []byte) []any {
	values := make([]any, len(raw))
	var cached [256]*big.Int
	for i, octet := range raw {
		if cached[octet] == nil {
			cached[octet] = integer(int(octet))
		}
		values[i] = cached[octet]
	}
	return values
}
