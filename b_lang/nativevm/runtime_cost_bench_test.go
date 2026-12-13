package main

import (
	"bytes"
	"io"
	"os"
	"testing"
)

// Measured work starts with a validated program and a new input reader.
// This file can also be overlaid on older revisions for paired comparisons.
func BenchmarkRuntimeProgram(b *testing.B) {
	path := os.Getenv("BEE_BENCH_COMB")
	if path == "" {
		b.Skip("set BEE_BENCH_COMB and BEE_BENCH_INPUT to frozen fixture paths")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		b.Fatal(err)
	}
	input, err := os.ReadFile(os.Getenv("BEE_BENCH_INPUT"))
	if err != nil {
		b.Fatal(err)
	}
	program := loadProgram(raw)
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		execute(program, bytes.NewReader(input), io.Discard)
	}
}
