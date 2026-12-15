// Run the same operations directly with no Bee code or generated workers.
package main

import (
	"bytes"
	"encoding/json"
	"net/url"
	"os"
)

type request struct {
	Raw, Sep []byte
	Count    int
	Path     []string
}

// Preserve nil and the empty slice, while avoiding JSON's base64 encoding.
func numbers(raw []byte) []int {
	if raw == nil {
		return nil
	}
	row := make([]int, len(raw))
	for i, v := range raw {
		row[i] = int(v)
	}
	return row
}

func main() {
	var batch []request
	if err := json.NewDecoder(os.Stdin).Decode(&batch); err != nil {
		panic(err)
	}
	var cut, split, trimmed, links []any
	for _, r := range batch {
		left, right, ok := bytes.Cut(r.Raw, r.Sep)
		cut = append(cut, map[string]any{"v0": numbers(left), "v1": numbers(right), "v2": ok})
		pieces := bytes.SplitN(r.Raw, r.Sep, r.Count)
		var groups [][]int
		if pieces != nil {
			groups = make([][]int, len(pieces))
			for i, p := range pieces {
				groups[i] = numbers(p)
			}
		}
		split = append(split, map[string]any{"v0": groups})
		trimmed = append(trimmed, map[string]any{"v0": numbers(bytes.TrimSpace(r.Raw))})
		address, err := url.JoinPath("https://example.org/a/", r.Path...)
		if err != nil {
			panic(err)
		}
		links = append(links, address)
	}
	out := json.NewEncoder(os.Stdout)
	for _, values := range [][]any{cut, split, trimmed, links} {
		if err := out.Encode(values); err != nil {
			panic(err)
		}
	}
}
