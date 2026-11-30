package main

import "fmt"

type Reading struct {
	Site string
	Temp int
	Ok   bool
}

func main() {
	readings := []Reading{
		{Site: "N", Temp: 18, Ok: true},
		{Site: "S", Temp: 24, Ok: true},
		{Site: "E", Temp: 31, Ok: false},
		{Site: "W", Temp: 15, Ok: true},
	}

	total := 0
	okCount := 0
	okSum := 0
	peak := 0

	for _, r := range readings {
		total++
		if r.Ok {
			okCount++
			okSum += r.Temp
			if okCount == 1 || r.Temp > peak {
				peak = r.Temp
			}
		}
	}

	fmt.Println(total)
	fmt.Println(okCount)
	fmt.Println(okSum)
	fmt.Println(peak)
}
