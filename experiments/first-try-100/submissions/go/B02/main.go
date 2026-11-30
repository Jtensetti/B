package main

import (
	"fmt"
	"math/big"
	"strings"
)

type USD struct {
	amount *big.Rat
}

func newUSD(s string) USD {
	r, ok := new(big.Rat).SetString(s)
	if !ok {
		panic("invalid USD amount: " + s)
	}
	return USD{amount: r}
}

func lineTotal(unitPrice USD, qty int) USD {
	q := big.NewRat(int64(qty), 1)
	return USD{amount: new(big.Rat).Mul(unitPrice.amount, q)}
}

func (u USD) String() string {
	out := u.amount.FloatString(10)
	if strings.Contains(out, ".") {
		out = strings.TrimRight(out, "0")
		out = strings.TrimRight(out, ".")
	}
	return out
}

func main() {
	fmt.Println(lineTotal(newUSD("19.99"), 3))
	fmt.Println(lineTotal(newUSD("0.15"), 7))
}
