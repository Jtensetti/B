package main

import (
	"encoding/json"
	"math"
	"math/big"
	"math/rand"
	"slices"
	"strconv"
	"strings"
	"testing"
)

func TestPackedOrderAndDecode(t *testing.T) {
	rng := rand.New(rand.NewSource(5282))
	for _, size := range []int{256, 257, 1027, 5171, 65536} {
		for _, span := range []int{2, 11, 45, 63, 64} {
			data := make([]int64, size)
			for i := range data {
				data[i] = int64(rng.Uint64() >> (64 - span))
			}
			if span == 64 {
				data[0], data[1] = math.MinInt64, math.MaxInt64
			}
			body, _ := json.Marshal(data)
			xs := packJSONInts(string(body))
			if xs == nil || !slices.Equal(xs.widen(), data) {
				t.Fatal("decode", span, size)
			}
			sorted := xs.ordered()
			if !slices.Equal(xs.data, data) || sorted.boxed != nil {
				t.Fatal("mutation or early boxing")
			}
			slices.Sort(data)
			if !slices.Equal(sorted.data, data) {
				t.Fatal("ordering", span, size)
			}
			for i, x := range sorted.materialize() {
				if x.(*big.Int).String() != strconv.FormatInt(data[i], 10) {
					t.Fatal(i)
				}
			}
		}
	}
	for _, bad := range []string{"01", "9223372036854775808", "-9223372036854775809", "1.5", "null", "1e2", "true", "1] trailing", ""} {
		if packJSONInts("["+strings.Repeat("3,", 512)+bad+"]") != nil {
			t.Fatal(bad)
		}
	}
}

func TestPackedFiltersAgainstMeteredInterpreter(t *testing.T) {
	rng := rand.New(rand.NewSource(453))
	for _, size := range []int{1, 127, 128, 129, 197, 512, 1025} {
		xs := &packedInts{data: make([]int64, size), maxMagnitude: 200}
		for i := range xs.data {
			xs.data[i] = int64(rng.Intn(400) - 200)
		}
		for _, op := range []string{"<", "<=", ">", ">=", "==", "!="} {
			for _, reverse := range []bool{false, true} {
				e := temperatureSummary(xs.materialize())
				fields := e.Value.(map[string]any)["fields"].([]any)
				fields[2] = []any{"net", "sum", json.Number("1"), nil, nil}
				fields[3] = []any{"all", "count", nil, nil, nil}
				pred := e.Operands[2]
				pred.Value = op
				if reverse {
					slices.Reverse(pred.Operands)
				}
				work := size * 100
				want := (&machine{work: &work}).summarize(e, &scope{})
				got := xs.summary(e)
				if got == nil || !equal(got, want) {
					t.Fatalf("size %d %s reversed %v", size, op, reverse)
				}
			}
		}
	}
}

func TestPackedBindingIsLazyAndFallsBackExactly(t *testing.T) {
	m := machine{preview: true}
	s := (&scope{}).child()
	input := "[" + strings.Repeat("1,", 512) + "9223372036854775807]"
	dec := &expr{Op: "builtin_from_json_preview", Type: "List[Int]", Value: "List[Int]", Operands: []*expr{{Op: "literal", Type: "Text", Value: input}}}
	s.values["v"] = m.binding(dec, s)
	xs := s.raw("v").(*packedInts)
	name := &expr{Op: "name", Type: "List[Int]", Value: "v"}
	sorted := m.binding(&expr{Op: "core", Value: "sorted", Type: name.Type, Operands: []*expr{name}}, s).(*packedInts)
	if sorted.data[512] != math.MaxInt64 {
		t.Fatal("unexpected maximum")
	}
	for _, i := range []int{-513, -1, 0, 511, 512, 513} {
		index := &expr{Op: "index", Operands: []*expr{name, {Op: "literal", Value: json.Number(strconv.Itoa(i))}}}
		got := m.eval(index, s)
		if i == 513 {
			if got != nil {
				t.Fatal("missing index")
			}
		} else if got == nil || got.(*big.Int).Int64() != xs.data[(i+513)%513] {
			t.Fatal(i)
		}
	}
	if xs.boxed != nil {
		t.Fatal("indexed list was boxed")
	}
	e := temperatureSummary(nil)
	d := e.Value.(map[string]any)
	d["fields"] = []any{[]any{"sum", "sum", json.Number("1"), nil, nil}}
	e.Operands[0] = name
	if xs.summary(e) != nil {
		t.Fatal("unchecked integer overflow")
	}
	got := m.summarize(e, s).(*object)
	if got.data["sum"].(*big.Int).String() != "9223372036854776319" {
		t.Fatal(got)
	}
	if xs.boxed == nil {
		t.Fatal("wide sum did not use reference path")
	}
	s.values["v"] = m.binding(dec, s)
	budget := 1000
	m.work = &budget
	if m.packedName(name, s) != nil {
		t.Fatal("skipped work accounting")
	}
	if _, ok := m.eval(name, s).([]any); !ok || budget != 999 {
		t.Fatal("work accounting")
	}
}

func TestPackedVectorOrder(t *testing.T) {
	if orderWords == nil {
		t.Skip("no native vector ordering on this CPU")
	}
	rng := rand.New(rand.NewSource(340))
	for n := 1; n <= 512; n++ {
		data := make([]int64, n)
		for i := range data {
			data[i] = int64(rng.Uint64())
		}
		data[0] = math.MaxInt64
		data[n-1] = math.MinInt64
		before := slices.Clone(data)
		got := orderWords(data)
		if !slices.Equal(data, before) {
			t.Fatal("input modified", n)
		}
		slices.Sort(before)
		if !slices.Equal(got, before) {
			t.Fatal("vector ordering", n)
		}
	}
	// Repeated pivots must return to the portable path without losing data.
	values := make([]int64, 4096)
	values[1] = 7
	if orderWords(values) != nil {
		t.Fatal("expected degenerate partition")
	}
	xs := &packedInts{data: values, maxMagnitude: 7}
	got := xs.ordered()
	if !slices.IsSorted(got.data) || got.data[len(values)-1] != 7 || values[1] != 7 {
		t.Fatal("degenerate input")
	}
}
