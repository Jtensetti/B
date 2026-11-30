package main

import "fmt"

type Task struct {
	Title string
	Pts   int
	Done  bool
}

func main() {
	tasks := []Task{
		{Title: "API", Pts: 5, Done: false},
		{Title: "UI", Pts: 3, Done: true},
		{Title: "DB", Pts: 8, Done: false},
	}

	updated := make([]Task, len(tasks))
	for i, t := range tasks {
		if t.Title == "API" {
			t.Done = true
		}
		updated[i] = t
	}

	donePts := 0
	openCount := 0
	for _, t := range updated {
		if t.Done {
			donePts += t.Pts
		} else {
			openCount++
		}
	}

	fmt.Println(donePts)
	fmt.Println(openCount)
}
