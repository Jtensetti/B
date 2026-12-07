package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"testing"
	"testing/iotest"
)

func testByteSummary() *expr {
	source := &expr{Op: "core", Value: "stdin_bytes", Type: "List[Int]"}
	value := &expr{Op: "name", Value: "b", Type: "Int"}
	bound := &expr{Op: "literal", Value: json.Number("128"), Type: "Int"}
	filter := &expr{Op: "cmp", Value: ">=", Type: "Bool", Operands: []*expr{value, bound}}
	return &expr{Op: "summarize", Value: map[string]any{
		"binder": "b", "fields": []any{
			[]any{"total", "count", nil, nil, nil},
			[]any{"high", "sum", json.Number("1"), json.Number("2"), nil},
		}}, Operands: []*expr{source, value, filter}}
}

func TestBinaryHistogramMatchesMeteredEvaluation(t *testing.T) {
	e := testByteSummary()
	for _, op := range []string{"core", "builtin"} {
		e.Operands[0].Op = op
		for _, data := range []string{"", "\x00\xff\xfe\r\n\x80", strings.Repeat("Malmö", 42000)} {
			fast := (&machine{in: bufio.NewReader(strings.NewReader(data))}).summarizeInputOctets(e)
			work := 2000000
			base := (&machine{in: bufio.NewReader(strings.NewReader(data)), work: &work}).summarize(e, &scope{})
			if fast == nil || !equal(fast, base) {
				t.Fatalf("%s len=%d: stream %v differs from reference %v", op, len(data), fast, base)
			}
		}
	}
	e.Operands[2] = &expr{Op: "core", Value: "read_line", Type: "Bool"}
	in := bufio.NewReader(strings.NewReader("untouched"))
	if (&machine{in: in}).summarizeInputOctets(e) != nil {
		t.Fatal("effectful guard must decline fusion")
	}
	if b, err := in.ReadByte(); err != nil || b != 'u' {
		t.Fatal("falling back must not consume input")
	}
}

func TestBinaryHistogramKeepsUnevenShortReads(t *testing.T) {
	e := testByteSummary()
	data := strings.Repeat("\xff\x00\x80a\x00\xfe\n", 23) + "\xff\x00\x80"
	work := 2000000
	want := (&machine{in: bufio.NewReader(strings.NewReader(data)), work: &work}).summarize(e, &scope{})
	for _, wrap := range []func(io.Reader) io.Reader{iotest.OneByteReader, iotest.HalfReader, iotest.DataErrReader} {
		got := (&machine{in: bufio.NewReader(wrap(strings.NewReader(data)))}).summarizeInputOctets(e)
		if got == nil || !equal(got, want) {
			t.Fatalf("short reads yielded %v, want %v", got, want)
		}
	}
}

type failedOctetInput struct{}

func (failedOctetInput) Read([]byte) (int, error) { return 0, errors.New("input unavailable") }

func TestBinaryHistogramReportsReadError(t *testing.T) {
	defer func() {
		r, ok := recover().(fault)
		if !ok || !strings.Contains(r.msg, "E_IO: input unavailable") {
			t.Fatalf("incorrect input error: %v", r)
		}
	}()
	(&machine{in: bufio.NewReader(failedOctetInput{})}).summarizeInputOctets(testByteSummary())
}
