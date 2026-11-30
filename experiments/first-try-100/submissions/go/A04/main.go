package main

import "fmt"

func tier(days int) string {
	switch {
	case days < 0:
		return "late"
	case days == 0:
		return "same-day"
	case days <= 2:
		return "express"
	case days <= 5:
		return "standard"
	default:
		return "economy"
	}
}

func main() {
	for _, d := range []int{-1, 0, 2, 5, 9} {
		fmt.Println(tier(d))
	}
}
