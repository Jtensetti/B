package main

import (
	"math"
	"math/big"
	"strings"
	"testing"
)

func TestCollectionPrintKeepsReprForNestedValues(t *testing.T) {
	row := newObject()
	row.set("it's", []any{true, nil, "å\n", integer(-7), math.Inf(1)})
	for _, mode := range []string{"print", "repr"} {
		if got := render([]any{row}, mode); got != `[{"it's": [True, None, 'å\n', -7, inf]}]` {
			t.Fatalf("%s changed collection text: %q", mode, got)
		}
	}
}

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

func TestLargeRecordArrayKeepsJSONBytes(t *testing.T) {
	items := make([]any, 257)
	for i := range items {
		o := newTypedObject([]string{"index", "items"})
		o.setTyped(0, integer(i))
		o.setTyped(1, []any{true, "långa\nsträngar", nil})
		items[i] = o
	}
	for mode, sep := range map[string]string{"compact": ",", "json": ", "} {
		var want strings.Builder
		want.WriteByte('[')
		for i, v := range items {
			if i != 0 {
				want.WriteString(sep)
			}
			want.WriteString(render(v, mode))
		}
		want.WriteByte(']')
		if render(items, mode) != want.String() {
			t.Fatal(mode, "array rendering changed")
		}
	}
}
