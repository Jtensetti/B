package main

import (
	"bufio"
	"encoding/json"
	"io"
	"math"
	"slices"
	"strings"
	"testing"
)

func TestPackedOrderReadProof(t *testing.T) {
	words := make([]int64, 4096)
	for i := range words {
		words[i] = int64(i%13-6) << 40
	}
	words[0], words[len(words)-1] = math.MaxInt64, math.MinInt64
	input, _ := json.Marshal(words)
	want := slices.Clone(words)
	slices.Sort(want)
	const list = "List[Int]"
	source := &expr{Op: "name", Type: list, Value: "original"}
	decoded := &expr{Op: "builtin_from_json_preview", Type: list, Value: list, Operands: []*expr{{Op: "literal", Type: "Text", Value: string(input)}}}
	sort := &expr{Op: "core", Type: list, Value: "sorted", Operands: []*expr{source}}
	tally := &expr{Op: "core", Type: "Int", Value: "len", Operands: []*expr{source}}
	nonempty := &expr{Op: "cmp", Type: "Bool", Value: ">", Operands: []*expr{tally, {Op: "literal", Type: "Int", Value: json.Number("0")}}}
	zero := &expr{Op: "literal", Type: "Int", Value: json.Number("0")}
	for _, extra := range []string{"private", "linked", "later", "function", "requires", "ensures"} {
		p := &program{Version: 2, Schema: "bir", Rules: 1, Edition: "0.39-preview"}
		p.Statements = []stmt{{Op: "let", Name: "original", Type: list, Expression: decoded}}
		fn := stmt{Op: "fn", Name: "observe", Type: "Int", Expression: zero}
		switch extra {
		case "function":
			fn.Expression = tally
		case "requires":
			fn.Requires = nonempty
		case "ensures":
			fn.Ensures = nonempty
		}
		p.Statements = append(p.Statements, fn, stmt{Op: "let", Name: "result", Type: list, Expression: sort})
		if extra == "later" {
			p.Statements = append(p.Statements, stmt{Op: "let", Name: "length", Type: "Int", Expression: tally})
		}
		if extra == "linked" {
			library := &program{Version: 2, Schema: "bir", Rules: 1, Edition: p.Edition, Statements: []stmt{fn}}
			attach(p, map[string]*program{"lib": library}, map[string]string{"observe": "lib.observe"})
		}
		checkProgram(p)
		m := instantiate(p, bufio.NewReader(strings.NewReader("")), io.Discard)
		if got := m.global.raw("result").(*packedInts); !slices.Equal(got.data, want) || got.boxed != nil {
			t.Fatal(extra, "incorrect order or early boxing")
		}
		original, kept := m.global.values["original"]
		moved := sortOwnedWords != nil && (extra == "private" || extra == "linked")
		if kept == moved {
			t.Fatal(extra, "unexpected buffer ownership")
		}
		if kept && !slices.Equal(original.(*packedInts).data, words) {
			t.Fatal(extra, "source changed")
		}
	}
}

func TestPackedBufferWidthAndExactRange(t *testing.T) {
	for _, first := range []int64{0, math.MaxInt32, math.MaxInt32 + 1, math.MaxInt64, math.MinInt64} {
		data := make([]int64, 800)
		data[0] = first
		body, _ := json.Marshal(data)
		xs := packJSONInts(string(body))
		if xs == nil || xs.at(0) != first || (xs.small != nil) != (int64(int32(first)) == first) {
			t.Fatal(first)
		}
		data[len(data)-1] = math.MinInt64
		body, _ = json.Marshal(data)
		xs = packJSONInts(string(body))
		if xs == nil || !slices.Equal(data, xs.data) || xs.maxMagnitude != uint64(1)<<63 {
			t.Fatal("late widening", first)
		}
	}
}

func TestPackedWordBoundaries(t *testing.T) {
	for _, digits := range []string{"", "00", "0", "01", "1", "999999999999999999", "1000000000000000000", "9223372036854775807", "9223372036854775808", "9223372036854775809", "9999999999999999999", "10000000000000000000", "18446744073709551615", "18446744073709551616"} {
		for _, sign := range []string{"", "-", "+"} {
			input := " \t\r\n" + sign + digits + ","
			slow, fast := orderedJSONCursor{rest: input}, orderedJSONCursor{rest: input}
			x, ok := slow.int64()
			y, accepted := fast.packedWord()
			if ok != accepted || ok && (x != y || slow.rest != fast.rest) {
				t.Fatalf("invalid packed word %q (%d %v versus %d %v)", input, x, ok, y, accepted)
			}
		}
	}
}
