package main

import (
	"fmt"
	"math"
)

func gcd(a, b int) int {
	if a < 0 {
		a = -a
	}
	if b < 0 {
		b = -b
	}
	for b != 0 {
		a, b = b, a%b
	}
	return a
}

func main() {
	fmt.Println(math.Hypot(3.0, 4.0))
	fmt.Println(gcd(48, 18))
}
