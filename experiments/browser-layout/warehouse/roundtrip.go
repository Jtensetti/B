package main

import (
	"encoding/json"
	"io"
	"os"
)

type batch struct {
	Bins []map[string]map[string]int64 `json:"bins"`
}

func main() {
	input, err := io.ReadAll(os.Stdin)
	if err != nil {
		panic(err)
	}
	var b batch
	if err = json.Unmarshal(input, &b); err != nil {
		panic(err)
	}
	if err = json.NewEncoder(os.Stdout).Encode(b); err != nil {
		panic(err)
	}
}
