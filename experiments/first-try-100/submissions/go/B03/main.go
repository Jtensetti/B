package main

import (
	"fmt"
	"math/big"
	"strings"
)

type USD struct {
	amount *big.Rat
}

type SEK struct {
	amount *big.Rat
}

type FxRate struct {
	sekPerUSD *big.Rat
}

func newUSD(s string) USD {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		panic("invalid USD amount: " + s)
	}
	return USD{amount: r}
}

func newFxRate(s string) FxRate {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		panic("invalid FX rate: " + s)
	}
	return FxRate{sekPerUSD: r}
}

func toSEK(usd USD, fx FxRate) SEK {
	return SEK{amount: new(big.Rat).Mul(usd.amount, fx.sekPerUSD)}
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
	fmt.Println(toSEK(newUSD("25"), newFxRate("10.4")))
}
