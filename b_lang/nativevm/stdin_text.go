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

func inputCapacityHint(input *bufio.Reader, file *os.File) (hint int, pipe bool) {
	return boundedInputCapacityHint(input, file, maxInputCapacityHint)
}

func boundedInputCapacityHint(input *bufio.Reader, file *os.File, ceiling int64) (hint int, pipe bool) {
	if file == nil {
		return 0, false
	}
	info, err := file.Stat()
	if err != nil {
		return 0, false
	}
	if info.Mode()&os.ModeNamedPipe != 0 {
		return 0, true
	}
	if !info.Mode().IsRegular() {
		return 0, false
	}
	pos, err := file.Seek(0, io.SeekCurrent)
	if err != nil || pos < 0 || pos > info.Size() {
		return 0, false
	}
	remaining := info.Size() - pos
	if remaining <= ceiling {
		// Include bytes already pulled into bufio by a previous line read.
		// This is an allocation hint only: continue to EOF if the file grows.
		size := remaining + int64(input.Buffered())
		if size >= 128<<10 && size <= ceiling {
			return int(size), false
		}
	}
	return 0, false
}

func readProgramInput(input *bufio.Reader, file *os.File) ([]byte, error) {
	hint, pipe := inputCapacityHint(input, file)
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

// A large regular file gives us a useful reservation hint. Build its text
// directly rather than copying all input bytes again when converting to Text.
func readProgramText(input *bufio.Reader, file *os.File) (string, error) {
	hint, pipe := inputCapacityHint(input, file)
	if hint >= 2<<20 {
		var out strings.Builder
		out.Grow(hint)
		_, err := io.Copy(&out, input)
		return out.String(), err
	}
	raw, err := readProgramBytes(input, hint, pipe)
	return string(raw), err
}

// Drain a stream in independently sized blocks and join it once. Unlike
// growing one slice until EOF, earlier bytes are not recopied on each growth.
func readChunkedInput(input io.Reader) ([]byte, error) {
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
			if len(blocks) == 0 {
				return block[:used], err
			}
			raw := make([]byte, total+used)
			offset := 0
			for _, booked := range blocks {
				offset += copy(raw[offset:], booked)
			}
			copy(raw[offset:], block[:used])
			return raw, err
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
