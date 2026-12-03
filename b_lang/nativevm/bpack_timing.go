package main

import (
	"fmt"
	"os"
	"time"
)

// Hive launch tracing is opt-in. It takes no timestamps when disabled and
// sends only fixed phase names and elapsed nanoseconds to stderr.
type hiveTiming struct {
	start time.Time
}

func startHiveTiming() *hiveTiming {
	if os.Getenv("BEE_HIVE_TIMING") != "1" {
		return nil
	}
	return &hiveTiming{start: time.Now()}
}

func (timing *hiveTiming) mark(phase string) {
	if timing != nil {
		fmt.Fprintf(os.Stderr, "BEE_HIVE_TIMING\t%s\t%d\n", phase, time.Since(timing.start).Nanoseconds())
	}
}
