package main

import (
	"encoding/json"
	"math/big"
	"math/rand"
	"testing"
)

func reducerTrial(items []any, typ string, spec ...[]any) *object {
	fields := make([]any, len(spec))
	for i, r := range spec {
		fields[i] = r
	}
	expression := &expr{Op: "summarize", Operands: []*expr{
		{Op: "literal", Value: items},
		{Op: "name", Type: typ, Value: "item"},
		{Op: "cmp", Value: ">", Operands: []*expr{{Op: "name", Value: "item"}, {Op: "literal", Value: json.Number("0")}}},
	}, Value: map[string]any{"binder": "item", "fields": fields}}
	return (&machine{}).summarize(expression, &scope{}).(*object)
}

func TestIntegerReducersAreExactAndPreserveInputs(t *testing.T) {
	r := rand.New(rand.NewSource(720))
	for sample := 0; sample < 4000; sample++ {
		expected, positive := new(big.Int), int64(0)
		var items []any
		var originals []string
		for i := 0; i < sample%39; i++ {
			n := big.NewInt(r.Int63() - r.Int63())
			n.Lsh(n, uint(r.Intn(80)))
			expected.Add(expected, n)
			if n.Sign() > 0 {
				positive++
			}
			items = append(items, n)
			originals = append(originals, n.String())
		}
		result := reducerTrial(items, "Int",
			[]any{"total", "sum", json.Number("1"), nil, nil},
			[]any{"rows", "count", nil, nil, nil},
			[]any{"positive", "count", nil, json.Number("2"), nil})
		total, _ := result.lookup("total")
		rows, _ := result.lookup("rows")
		count, _ := result.lookup("positive")
		if total.(*big.Int).Cmp(expected) != 0 || rows.(*big.Int).Int64() != int64(len(items)) ||
			count.(*big.Int).Int64() != positive {
			t.Fatalf("trial %d wrong result: %v", sample, result)
		}
		for i, item := range items {
			if item.(*big.Int).String() != originals[i] {
				t.Fatalf("input row %d was mutated", i)
			}
		}
	}
}

func TestReducersRetainFloatPromotionAndLegacyDuplicateKeys(t *testing.T) {
	promoted := reducerTrial([]any{integer(1), float64(2.5), integer(3)}, "Int",
		[]any{"total", "sum", json.Number("1"), nil, nil})
	if got, _ := promoted.lookup("total"); got != 6.5 {
		t.Fatalf("mixed sum: got %v", got)
	}
	both := reducerTrial([]any{integer(2), integer(5)}, "Int",
		[]any{"same", "count", nil, nil, nil},
		[]any{"same", "sum", json.Number("1"), nil, nil})
	if got, _ := both.lookup("same"); got.(*big.Int).Int64() != 9 {
		t.Fatalf("legacy shared accumulator: got %d", got)
	}
}
