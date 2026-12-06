package main

import (
	"bufio"
	"bytes"
	"io"
	"math/big"
	"os"
)

const maxInputCapacityHint = 64 << 20

func readProgramInput(input *bufio.Reader, file *os.File) ([]byte, error) {
	if file != nil {
		info, err := file.Stat()
		if err == nil && info.Mode()&os.ModeNamedPipe != 0 {
			return readChunkedInput(input)
		}
		if err == nil && info.Mode().IsRegular() {
			if pos, err := file.Seek(0, io.SeekCurrent); err == nil && pos >= 0 && pos <= info.Size() {
				// Include bytes already pulled into bufio by a previous line read.
				// This is an allocation hint only: continue to EOF if the file grows.
				remaining := info.Size() - pos
				if remaining <= maxInputCapacityHint {
					hint := remaining + int64(input.Buffered())
					if hint >= 128<<10 && hint <= maxInputCapacityHint {
						var out bytes.Buffer
						out.Grow(int(hint) + bytes.MinRead)
						_, err := out.ReadFrom(input)
						return out.Bytes(), err
					}
				}
			}
		}
	}
	return io.ReadAll(input)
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
