package main

import "fmt"

func computeTariffCents(n int) int {
	return n * 200
}

func tariff(n int) int {
	return computeTariffCents(n) / 100
}

func main() {
	fmt.Println(tariff(7))
}
