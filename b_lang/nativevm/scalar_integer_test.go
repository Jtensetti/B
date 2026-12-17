package main

import (
	"math/big"
	"math/rand"
	"testing"
)

func TestScalarIntegerText(t *testing.T) {
	var m machine
	check := func(n *big.Int) {
		want := n.String()
		for _, mode := range []string{"print", "repr", "json", "compact"} {
			if got := render(n, mode); got != want {
				t.Fatalf("%s returned %q, want %q", mode, got, want)
			}
		}
		for _, name := range []string{"text", "to_text", "to_json", "json_encode"} {
			if got := m.word(name, []any{n}); got != want {
				t.Fatalf("%s returned %q, want %q", name, got, want)
			}
		}
	}
	for _, raw := range []string{"0", "-1", "9", "99", "100", "-9223372036854775808", "9223372036854775807", "-9223372036854775809", "9223372036854775808", "18446744073709551615", "18446744073709551616"} {
		n, _ := new(big.Int).SetString(raw, 10)
		check(n)
	}
	r := rand.New(rand.NewSource(1729))
	for i := 0; i < 256; i++ {
		n := new(big.Int).Rand(r, new(big.Int).Lsh(big.NewInt(1), uint(1+i)))
		check(n)
		check(n.Neg(n))
	}
}

func TestSmallDecimalTextDoesNotAllocate(t *testing.T) {
	var got string
	n := big.NewInt(9)
	if count := testing.AllocsPerRun(100, func() { got = render(n, "print") }); count != 0 || got != "9" {
		t.Fatalf("rendered %q using %.1f allocations", got, count)
	}
}
