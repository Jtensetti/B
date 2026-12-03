package main

import (
	_ "embed"
	"encoding/json"
	"sync"
)

//go:embed source-words.json
var sourceWordData []byte

var sourceWords = sync.OnceValue(func() map[string]string {
	var words map[string]string
	if err := json.Unmarshal(sourceWordData, &words); err != nil {
		panic(err)
	}
	return words
})

var originalWords = sync.OnceValue(func() map[string]string {
	words := make(map[string]string, len(sourceWords()))
	for newName, oldName := range sourceWords() {
		words[oldName] = newName
	}
	for old, canonical := range map[string]string{
		"contains": "str_contains", "starts_with": "str_starts", "ends_with": "str_ends",
		"split": "str_split", "replace": "str_replace", "min_of": "min", "max_of": "max",
	} {
		words[old] = words[canonical]
	}
	return words
})
