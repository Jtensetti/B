package main

import "fmt"

func spikes(xs []int) int {
	count := 0
	for i := 1; i < len(xs); i++ {
		if xs[i]-xs[i-1] >= 5 {
			count++
		}
	}
	return count
}

func main() {
	fmt.Println(spikes([]int{10, 12, 18, 25, 24, 30}))
	fmt.Println(spikes([]int{5, 5, 5}))
}
