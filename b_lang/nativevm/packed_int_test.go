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
	if sum, _ := got.lookup("sum"); sum.(*big.Int).String() != "9223372036854776319" {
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

func TestPackedSummaryPlansReuseOnlyShape(t *testing.T) {
	e := temperatureSummary(nil)
	e.Operands[0] = &expr{Op: "name", Value: "temperatures", Type: "List[Int]"}
	row := e.Operands[1]
	cmp := func(op string, limit *expr) *expr {
		return &expr{Op: "cmp", Value: op, Type: "Bool", Operands: []*expr{row, limit}}
	}
	limit := &expr{Op: "literal", Type: "Int", Value: json.Number("18")}
	e.Operands = append(e.Operands, cmp("==", limit), cmp(">=", e.Operands[2].Operands[1]), cmp("!=", limit))
	fields := e.Value.(map[string]any)["fields"].([]any)
	fields[2] = []any{"normal", "count", nil, json.Number("3"), nil}
	fields[3] = []any{"above", "sum", json.Number("1"), json.Number("4"), nil}
	fields = append(fields, []any{"unusual", "sum", json.Number("1"), json.Number("5"), nil})
	e.Value.(map[string]any)["fields"] = fields
	before, err := json.Marshal(e)
	if err != nil {
		t.Fatal(err)
	}
	validateEdition(e, true)
	if e.selection == nil || len(e.selection.tests) != 2 {
		t.Fatal("complements should share scans")
	}
	after, err := json.Marshal(e)
	if err != nil || string(after) != string(before) {
		t.Fatal("plan changed the wire program")
	}
	for _, values := range [][]int32{{-33, -32, 1, 18, 18}, {1, 2, 3}, {18, 19, -99, -42}, {-32}} {
		xs := &packedInts{small: values, maxMagnitude: 99}
		s := (&scope{}).child()
		s.values["temperatures"] = xs
		got := (&machine{preview: true}).summarize(e, s)
		if xs.boxed != nil {
			t.Fatal("unexpected fallback")
		}
		budget := 1000
		want := (&machine{preview: true, work: &budget}).summarize(e, s)
		if !equal(got, want) || render(got, "print") != render(want, "print") {
			t.Fatal(values, got, want)
		}
	}
	fields[1] = fields[0]
	validateEdition(e, true)
	if e.selection != nil {
		t.Fatal("duplicate key should fall back")
	}
}

func TestPackedSummaryRefusesComputedGuards(t *testing.T) {
	e := temperatureSummary(nil)
	d := e.Value.(map[string]any)
	d["fields"] = d["fields"].([]any)[:2]
	e.Operands[2].Operands[1] = &expr{Op: "core", Value: "read_line"}
	if planPackedSummary(e) != nil {
		t.Fatal("cannot move an effectful predicate")
	}
}
