package main

import (
	"sync"
	"testing"
)

func TestSourceDecimalLiteral(t *testing.T) {
	// Normal lexing, summary defaults and native examples share this grammar.
	accepted := []string{"0", "7", "12", "0.00", "100.010", "9999999999999999999999999999999999999"}
	rejected := []string{"", ".", "01", "00.1", "1.", ".2", "1.2.3", "-0", "+4", "1e2", "1_000", " 2", "2\n", "٢", "１", "1\x00"}
	var group sync.WaitGroup
	start := make(chan struct{})
	for i := 0; i < 16; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
			<-start
			for _, token := range accepted {
				if !decimalLiteral(token) {
					t.Errorf("rejected %q", token)
				}
			}
			for _, token := range rejected {
				if decimalLiteral(token) {
					t.Errorf("accepted %q", token)
				}
			}
		}()
	}
	close(start)
	group.Wait()
}
