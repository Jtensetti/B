package main

import (
	"encoding/json"
	"fmt"
	"math"
	"math/big"
	"testing"
)

func TestEngineCachesOnlyExactNumericLiterals(t *testing.T) {
	m := &machine{literals: map[json.Number]any{}}
	n := json.Number("9007199254740993")
	first := m.numericLiteral(n).(*big.Int)
	if got := arithmetic("add", first, integer(7)).(*big.Int).String(); got != "9007199254741000" {
		t.Fatal(got)
	}
	if got := total([]any{first, first}).(*big.Int).String(); got != "18014398509481986" {
		t.Fatal(got)
	}
	if got := m.numericLiteral(n).(*big.Int); got != first || got.String() != string(n) {
		t.Fatalf("cached literal changed: %s", got)
	}
	if !math.Signbit(m.numericLiteral("-0.0").(float64)) || math.Signbit(m.numericLiteral("0.0").(float64)) {
		t.Fatal("negative and positive zero must remain distinct")
	}
	if _, ok := m.numericLiteral("1e0").(float64); !ok {
		t.Fatal("expected Float for scientific notation")
	}
	zero := &machine{} // Analysis does not enable runtime memoization.
	zero.numericLiteral("1")
	if zero.literals != nil {
		t.Fatal("analysis populated a runtime cache")
	}
	for i := 0; i < 300; i++ {
		m.numericLiteral(json.Number(fmt.Sprintf("%d", i)))
	}
	if len(m.literals) != 256 {
		t.Fatal("numeric literal cache must be bounded")
	}
}
