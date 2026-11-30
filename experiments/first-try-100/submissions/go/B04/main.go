package main

import "fmt"

type Length struct {
	km float64
}

func kilometers(v float64) Length {
	return Length{km: v}
}

type Duration struct {
	hours float64
}

func minutes(v float64) Duration {
	return Duration{hours: v / 60.0}
}

type Speed float64

func avgSpeed(d Length, t Duration) Speed {
	return Speed(d.km / t.hours)
}

func main() {
	fmt.Println(avgSpeed(kilometers(90), minutes(90)))
}
