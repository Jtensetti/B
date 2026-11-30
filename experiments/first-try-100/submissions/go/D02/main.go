package main

import (
	"fmt"
	"math"
)

func main() {
	xs := []float64{2, 4, 4, 4, 5, 5, 7, 9}
	sum := 0.0
	for _, x := range xs {
		sum += x
	}
	mean := sum / float64(len(xs))

	varSqSum := 0.0
	for _, x := range xs {
		diff := x - mean
		varSqSum += diff * diff
	}
	stddev := math.Sqrt(varSqSum / float64(len(xs)))

	fmt.Println(mean)
	fmt.Println(stddev)
}
