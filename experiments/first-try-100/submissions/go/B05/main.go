package main

import "fmt"

type Celsius float64
type Fahrenheit float64

func toFahrenheit(c Celsius) Fahrenheit {
	return Fahrenheit(float64(c)*9.0/5.0 + 32.0)
}

func main() {
	for _, c := range []Celsius{0, 20, 100} {
		fmt.Println(toFahrenheit(c))
	}
}
