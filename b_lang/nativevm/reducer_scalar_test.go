package main

import (
	"encoding/json"
	"math/big"
	"math/rand"
	"testing"
)

// Temperatures in tenths of a degree. A cold excursion is below -3.2 C.
func temperatureSummary(readings []any) *expr {
	value := &expr{Op: "name", Value: "reading", Type: "Int"}
	limit := &expr{Op: "neg", Type: "Int", Operands: []*expr{{Op: "literal", Type: "Int", Value: json.Number("32")}}}
	cold := &expr{Op: "cmp", Type: "Bool", Value: "<", Operands: []*expr{value, limit}}
	return &expr{Op: "summarize", Value: map[string]any{
		"binder": "reading", "fields": []any{
			[]any{"excursions", "count", nil, json.Number("2"), nil},
			[]any{"total", "sum", json.Number("1"), json.Number("2"), nil},
			[]any{"lowest", "min", json.Number("1"), json.Number("2"), json.Number("99")},
			[]any{"highest", "max", json.Number("1"), json.Number("2"), json.Number("99")},
		}}, Operands: []*expr{{Op: "literal", Value: readings}, value, cold}}
}

func TestIntBinderPredicatesMatchEvaluator(t *testing.T) {
	e := temperatureSummary(nil)
	row, cmp := e.Operands[1], e.Operands[2]
	rng := rand.New(rand.NewSource(214))
	s := (&scope{}).child()
	limits := []string{"0", "-1", "9007199254740993", "9223372036854775808", "340282366920938463463374607431768211456"}
	for _, digits := range limits {
		limit, _ := new(big.Int).SetString(digits, 10)
		literal := &expr{Op: "literal", Type: "Int", Value: json.Number(digits)}
		for _, sign := range []bool{false, true} {
			bound := literal
			n := new(big.Int).Set(limit)
			if sign {
				bound = &expr{Op: "neg", Type: "Int", Operands: []*expr{literal}}
				n.Neg(n)
			}
			for _, op := range []string{"<", "<=", ">", ">=", "==", "!="} {
				cmp.Value = op
				for _, pair := range [][]*expr{{row, bound}, {bound, row}} {
					cmp.Operands = pair
					predicate := planRowPredicate(cmp, "reading")
					if predicate == nil {
						t.Fatalf("unplanned signed comparison %s %s", op, digits)
					}
					for i := 0; i < 32; i++ {
						delta := big.NewInt(int64(i - 1))
						if i >= 3 {
							delta.Lsh(big.NewInt(int64(rng.Uint64())), uint(rng.Intn(80)))
						}
						v := new(big.Int).Add(n, delta)
						s.values["reading"] = v
						got, ok := predicate(v)
						if !ok || got != (&machine{}).eval(cmp, s) {
							t.Fatalf("comparison mismatch %v %s %s", v, op, n)
						}
					}
				}
			}
		}
	}
}

func TestIntBinderPredicateFallbacks(t *testing.T) {
	cmp := temperatureSummary(nil).Operands[2]
	check := planRowPredicate(cmp, "reading")
	if check == nil || planRowPredicate(cmp, "outer") != nil {
		t.Fatal("incorrect binder resolution")
	}
	for _, v := range []any{nil, (*big.Int)(nil), 3.0, true, "1"} {
		if _, ok := check(v); ok {
			t.Fatalf("incorrectly planned %v", v)
		}
	}
	for _, bound := range []*expr{
		{Op: "literal", Value: json.Number("1.0")},
		{Op: "literal", Value: json.Number("1e3")},
		{Op: "name", Value: "outer", Type: "Int"},
		{Op: "guard", Type: "Int", Operands: []*expr{{Op: "literal", Value: json.Number("1")}}},
		{Op: "neg", Type: "Int", Operands: []*expr{{Op: "call"}}},
	} {
		cmp.Operands[1] = bound
		if planRowPredicate(cmp, "reading") != nil {
			t.Fatalf("unexpected plan for %v", bound)
		}
	}
}

func TestIntBinderSummaryMatchesMeteredEvaluation(t *testing.T) {
	rng := rand.New(rand.NewSource(318))
	for sample := 0; sample < 150; sample++ {
		var rows []any
		for i := 0; i < sample%55; i++ {
			x := big.NewInt(int64(rng.Uint64()))
			rows = append(rows, x.Lsh(x, uint(rng.Intn(64))))
		}
		if sample%4 == 1 {
			rows = append(rows, -40.5, 2.75)
		}
		e := temperatureSummary(rows)
		work := 10000
		expected := (&machine{work: &work}).summarize(e, &scope{})
		actual := (&machine{}).summarize(e, &scope{})
		if !equal(actual, expected) {
			t.Fatalf("sample %d: %v vs %v", sample, actual, expected)
		}
	}
}

func BenchmarkTemperatureSummary(b *testing.B) {
	rng := rand.New(rand.NewSource(642))
	rows := make([]any, 65536)
	for i := range rows {
		rows[i] = integer(rng.Intn(250) - 85)
	}
	e := temperatureSummary(rows)
	m := &machine{literals: map[json.Number]any{}}
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.summarize(e, &scope{})
	}
}
