package main

import (
	"fmt"
	"math/big"
	"strings"
)

type SEK struct {
	amount *big.Rat
}

func newSEK(s string) SEK {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		panic("invalid SEK amount: " + s)
	}
	return SEK{amount: r}
}

func addSEK(a, b SEK) SEK {
	return SEK{amount: new(big.Rat).Add(a.amount, b.amount)}
}

func (s SEK) String() string {
	out := s.amount.FloatString(10)
	if strings.Contains(out, ".") {
		out = strings.TrimRight(out, "0")
		out = strings.TrimRight(out, ".")
	}
	return out
}

func main() {
	fmt.Println(addSEK(newSEK("0.1"), newSEK("0.2")))
	fmt.Println(addSEK(newSEK("19.95"), newSEK("0.05")))
}
