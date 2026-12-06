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
