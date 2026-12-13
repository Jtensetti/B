// Independent Go implementations of the invoice task. Build with
// -ldflags '-X main.method=stream' to decode one record at a time.
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
)

var method = "bulk"

type entry struct {
	Amount *int64 `json:"amount_cents"`
	Status string `json:"status"`
}

type report struct {
	Rows         int   `json:"rows"`
	SettledCount int   `json:"settled_count"`
	SettledCents int64 `json:"settled_cents"`
	PendingCount int   `json:"pending_count"`
	PendingCents int64 `json:"pending_cents"`
}

func (r *report) add(e entry) bool {
	if r.Rows >= 1_000_000 || e.Amount == nil || *e.Amount < 0 || *e.Amount > 1_000_000_000_000 {
		return false
	}
	switch e.Status {
	case "settled":
		r.SettledCount++
		r.SettledCents += *e.Amount
	case "pending":
		r.PendingCount++
		r.PendingCents += *e.Amount
	default:
		return false
	}
	r.Rows++
	return true
}

func bulk(in io.Reader, r *report) bool {
	data, err := io.ReadAll(in)
	var rows []entry
	if err != nil || json.Unmarshal(data, &rows) != nil || rows == nil || len(rows) > 1_000_000 {
		return false
	}
	for _, e := range rows {
		if !r.add(e) {
			return false
		}
	}
	return true
}

func stream(in io.Reader, r *report) bool {
	dec := json.NewDecoder(in)
	if t, err := dec.Token(); err != nil || t != json.Delim('[') {
		return false
	}
	for dec.More() {
		var e entry
		if dec.Decode(&e) != nil || !r.add(e) {
			return false
		}
	}
	if t, err := dec.Token(); err != nil || t != json.Delim(']') {
		return false
	}
	_, err := dec.Token()
	return err == io.EOF
}

func main() {
	run := bulk
	if method == "stream" {
		run = stream
	}
	var totals report
	if !run(os.Stdin, &totals) || json.NewEncoder(os.Stdout).Encode(totals) != nil {
		fmt.Fprintln(os.Stderr, "invalid invoice input or output")
		os.Exit(1)
	}
}
