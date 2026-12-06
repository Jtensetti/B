package main

import (
	"math"
	"math/big"
	"testing"
)

func TestJSONCollectionRenderingKeepsHistoricalBytes(t *testing.T) {
	large := new(big.Int).Lsh(big.NewInt(1), 100)
	row := newTypedObject([]string{"z\n", "id", "amount", "checks"})
	row.setTyped(0, "Å🐝\t\b\f\x00\\\"\xff")
	row.setTyped(1, big.NewInt(math.MinInt64))
	row.setTyped(2, large)
	row.setTyped(3, []any{true, nil, math.Copysign(0, -1), []any{}})
	report := newObject()
	report.set("records", []any{row})
	report.set("empty", newObject())
	cases := map[string]string{
		"json":    `{"records": [{"z\n": "Å🐝\t\b\f\u0000\\\"�", "id": -9223372036854775808, "amount": 1267650600228229401496703205376, "checks": [true, null, -0.0, []]}], "empty": {}}`,
		"compact": `{"records":[{"z\n":"Å🐝\t\b\f\u0000\\\"�","id":-9223372036854775808,"amount":1267650600228229401496703205376,"checks":[true,null,-0.0,[]]}],"empty":{}}`,
	}
	for mode, want := range cases {
		if got := render(report, mode); got != want {
			t.Fatalf("%s changed JSON bytes: got %q; want %q", mode, got, want)
		}
	}
}

func TestJSONCollectionRenderingKeepsNonfinitePolicy(t *testing.T) {
	values := []any{[]any{math.NaN(), math.Inf(1), math.Inf(-1)}}
	if got := render(values, "json"); got != "[[NaN, Infinity, -Infinity]]" {
		t.Fatalf("historical spaced JSON changed: %q", got)
	}
	defer func() {
		if got := recover(); got != (fault{"E_VALUE: nonfinite JSON number"}) {
			t.Fatalf("compact JSON returned the wrong failure: %v", got)
		}
	}()
	render(values, "compact")
}
