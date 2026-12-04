package main

import (
	"bufio"
	"encoding/json"
	"math/rand"
	"strings"
	"testing"
)

func deleteLiteral(value string) *expr { return &expr{Op: "literal", Type: "Text", Value: value} }

func replaceNode(base, from, to *expr) *expr {
	return &expr{Op: "core", Type: "Text", Value: "str_replace", Operands: []*expr{base, from, to}}
}

func deleteChain(input *expr, chars string) *expr {
	for i := 0; i < len(chars); i++ {
		input = replaceNode(input, deleteLiteral(chars[i:i+1]), deleteLiteral(""))
	}
	return input
}

func TestASCIIDeletesKeepWireAndOptionalMeter(t *testing.T) {
	line := &expr{Op: "core", Type: "Text", Value: "read_line"}
	e := deleteChain(line, "0123456789")
	wire, err := json.Marshal(e)
	if err != nil {
		t.Fatal(err)
	}
	validate(e)
	after, err := json.Marshal(e)
	if err != nil || string(wire) != string(after) || e.delete == nil || e.delete.input != line {
		t.Fatalf("changed wire or missed plan: %s (%v)", after, err)
	}
	m := machine{in: bufio.NewReader(strings.NewReader("12a34å567b89\nsecond\n"))}
	if got := m.eval(e, &scope{}); got != "aåb" {
		t.Fatalf("got %q", got)
	}
	if got := m.word("read_line", nil); got != "second" {
		t.Fatalf("input evaluated more than once: next line %q", got)
	}
	budget := 31 // The root operand plus ten calls with two literal arguments each.
	m = machine{in: bufio.NewReader(strings.NewReader("000123456789\n")), work: &budget}
	if got := m.eval(e, &scope{}); got != "" || budget != 0 {
		t.Fatalf("metered evaluation changed: %q, remaining %d", got, budget)
	}
}

func TestASCIIDeletesStopAtOtherReplacementOperations(t *testing.T) {
	node := deleteChain(deleteLiteral("0åô😀"), "012")
	for _, pair := range [][2]*expr{
		{deleteLiteral(""), deleteLiteral("")},
		{deleteLiteral("01"), deleteLiteral("")},
		{deleteLiteral("å"), deleteLiteral("")},
		{deleteLiteral("0"), deleteLiteral("X")},
		{{Op: "name", Value: "dynamic"}, deleteLiteral("")},
	} {
		cut := replaceNode(node, pair[0], pair[1])
		validate(cut)
		if cut.delete != nil {
			t.Fatalf("planned ineligible operation: %#v", cut)
		}
		e := deleteChain(cut, "012")
		validate(e)
		if e.delete == nil || e.delete.input != cut {
			t.Fatalf("plan crossed non-eligible operation: %#v", e.delete)
		}
	}
}

func TestASCIIDeletesAgreeWithSequentialBytes(t *testing.T) {
	random := rand.New(rand.NewSource(20261204))
	for sample := 0; sample < 12000; sample++ {
		raw := make([]byte, sample%97)
		random.Read(raw)
		raw = append(raw, []byte("Åä🌼e\u0301\x00")...)
		var deletion [12]byte
		for i := range deletion {
			deletion[i] = byte(random.Intn(128))
		}
		deletion[0], deletion[1] = 'A', 'A'
		expected := string(raw)
		for i := range deletion {
			expected = strings.ReplaceAll(expected, string(deletion[i:i+1]), "")
		}
		root := deleteChain(deleteLiteral(string(raw)), string(deletion[:]))
		validate(root)
		if got := (&machine{}).eval(root, &scope{}); got != expected {
			t.Fatalf("sample %d: %q, want %q", sample, got, expected)
		}
	}
}
