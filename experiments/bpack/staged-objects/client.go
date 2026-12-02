// Read the sealed IANA tables without using a host timezone database.
package main

import (
	"fmt"
	"os"
	"path/filepath"
	"time"
)

func main() {
	instant := time.Date(2024, 7, 1, 12, 0, 0, 0, time.UTC)
	for _, name := range []string{"Asia/Kolkata", "America/New_York", "Europe/Stockholm"} {
		raw, err := os.ReadFile(filepath.Join(os.Getenv("BPACK_ROOT"), "zones", filepath.FromSlash(name)))
		if err != nil {
			panic(err)
		}
		zone, err := time.LoadLocationFromTZData(name, raw)
		if err != nil {
			panic(err)
		}
		_, seconds := instant.In(zone).Zone()
		fmt.Println(seconds)
	}
}
