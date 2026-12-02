package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"testing"
	"time"
)

func TestDistributionCanMoveWhileClientIsRunning(t *testing.T) {
	const envKey = "B_TEST_LIVE_ARCHIVE"
	const testArg = "-test.run=^TestDistributionCanMoveWhileClientIsRunning$"
	if archive := os.Getenv(envKey); archive != "" {
		if os.Getenv("BPACK_ROOT") != "" {
			fmt.Println("ready")
			var command [1]byte
			if _, err := os.Stdin.Read(command[:]); err != nil || command[0] != 'q' {
				t.Fatalf("client lost input after release: %v", err)
			}
			return
		}
		if code, err := runBundle(archive, []string{testArg}); code != 0 || err != nil {
			t.Fatalf("launch: code %d, error %v", code, err)
		}
		return
	}

	program, err := os.ReadFile(os.Args[0])
	if err != nil {
		t.Fatal(err)
	}
	entry := "bin/client"
	if runtime.GOOS == "windows" {
		entry += ".exe"
	}
	archive := writeTestBundle(t, program, runtime.GOOS, entry)
	t.Setenv("BPACK_CACHE", t.TempDir())
	t.Setenv("BPACK_ROOT", "")
	t.Setenv(envKey, archive)
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	launcher := exec.CommandContext(ctx, os.Args[0], testArg)
	launcher.Stderr = os.Stderr
	input, err := launcher.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	output, err := launcher.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = launcher.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		input.Close()
		if launcher.ProcessState == nil {
			launcher.Wait()
		}
	}()
	reader := bufio.NewReader(output)
	if marker, err := reader.ReadString('\n'); err != nil || marker != "ready\n" {
		t.Fatalf("client readiness: %q, %v", marker, err)
	}
	if err = os.Rename(archive, archive+".previous"); err != nil {
		t.Fatal(err)
	}
	if _, err = input.Write([]byte{'q'}); err != nil {
		t.Fatal(err)
	}
	if err = launcher.Wait(); err != nil {
		t.Fatal(err)
	}
}
