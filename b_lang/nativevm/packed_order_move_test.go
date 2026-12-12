package main

import (
	"bufio"
	"encoding/json"
	"io"
	"math"
	"math/rand"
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

func TestPackedOrderRetainsSignedColumns(t *testing.T) {
	rng := rand.New(rand.NewSource(441))
	for _, n := range []int{1, 255, 256, 257, 1023, 1024, 1025, 65537} {
		for _, pattern := range []string{"mixed", "reverse", "ordered", "low", "equal"} {
			raw := make([]int32, n)
			for i := range raw {
				switch pattern {
				case "mixed":
					raw[i] = int32(rng.Uint32())
				case "reverse":
					raw[i] = int32(n/2-i) / 2
				case "ordered":
					raw[i] = int32(i-n/2) / 2
				case "low":
					raw[i] = int32(rng.Intn(32) - 16)
				}
			}
			if pattern == "mixed" && n > 1 {
				raw[0], raw[1] = math.MaxInt32, math.MinInt32
			}
			before := slices.Clone(raw)
			want := slices.Clone(raw)
			slices.Sort(want)
			if !slices.Equal(radixWords(raw), want) || !slices.Equal(raw, before) {
				t.Fatal(n, pattern, "portable order or source changed")
			}
			xs := &packedInts{small: raw, maxMagnitude: 1 << 31}
			got := xs.ordered()
			if xs.small == nil || xs.data != nil || !slices.Equal(xs.small, before) ||
				got.size() != n || got.maxMagnitude != xs.maxMagnitude || got.boxed != nil {
				t.Fatal(n, pattern, "source widened, changed, or output lost metadata")
			}
			if (pattern == "reverse" || pattern == "ordered" || pattern == "equal" ||
				n < 1024 || sortOwnedWords == nil) && got.small == nil {
				t.Fatal(n, pattern, "unnecessary widening")
			}
			for i, v := range want {
				if got.at(i) != int64(v) {
					t.Fatal(n, pattern, i, "incorrect order")
				}
			}
		}
	}
}

func TestPackedGuardedOrderOwnership(t *testing.T) {
	const list = "List[Int]"
	name := &expr{Op: "name", Type: list, Value: "src"}
	sort := &expr{Op: "core", Type: list, Value: "sorted", Operands: []*expr{name}}
	guard := &expr{Op: "guard", Type: list, Operands: []*expr{sort}}
	for _, kind := range []string{"narrow", "wide", "different guard", "boxed", "shared", "reverse"} {
		xs := &packedInts{small: make([]int32, 4097), maxMagnitude: 4097}
		for i := range xs.small {
			xs.small[i] = int32((i % 13) - 6)
			if kind == "reverse" {
				xs.small[i] = int32(len(xs.small) - i)
			}
		}
		if kind == "wide" {
			xs.widen()
			xs.data[0], xs.data[1], xs.maxMagnitude = math.MaxInt64, math.MinInt64, 1<<63
		}
		before := make([]int64, xs.size())
		for i := range before {
			before[i] = xs.at(i)
		}
		code := []stmt{{Op: "let", Name: "dst", Type: list, Expression: guard}}
		guard.Type = list
		switch kind {
		case "different guard":
			guard.Type = "List[Float]"
		case "boxed":
			xs.materialize()
		case "shared":
			code = append(code, stmt{Op: "print", Expression: name})
		}
		m := machine{preview: true, global: (&scope{}).child()}
		m.global.values["src"] = xs
		var uses packedReads
		moved := m.takePackedOrder(code, 0, &uses)
		wantMove := sortOwnedWords != nil && (kind == "narrow" || kind == "wide" || kind == "reverse")
		if moved != wantMove {
			t.Fatal(kind, "unexpected move decision", moved)
		}
		if moved {
			if _, found := m.global.values["src"]; found || m.global.raw("dst") != xs || xs.boxed != nil {
				t.Fatal(kind, "borrowed or boxed source")
			}
			slices.Sort(before)
		}
		for i, v := range before {
			if xs.at(i) != v {
				t.Fatal(kind, i, "bad permutation")
			}
		}
	}
}
