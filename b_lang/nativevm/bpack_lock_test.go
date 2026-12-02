//go:build windows || linux || darwin

package main

import (
	"bufio"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func TestWaitingMaterializerSurvivesKilledPublisher(t *testing.T) {
	const envKey = "B_TEST_LOCKED_TARGET"
	if tree := os.Getenv(envKey); tree != "" {
		lock, err := lockBundleTarget(tree)
		if err != nil {
			t.Fatal(err)
		}
		defer lock.Close()
		fmt.Println("locked")
		var one [1]byte
		os.Stdin.Read(one[:])
		return
	}
	b, target := newTestBundle(t, "library-data", runtime.GOOS)
	files, err := b.validateFiles(target)
	if err != nil {
		t.Fatal(err)
	}
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	trees := filepath.Join(cache, "targets")
	if err := makeDirectory(trees); err != nil {
		t.Fatal(err)
	}
	tree := filepath.Join(trees, b.key+"-"+runtime.GOOS+"-"+runtime.GOARCH)
	child := exec.Command(os.Args[0], "-test.run=^TestWaitingMaterializerSurvivesKilledPublisher$")
	child.Env = append(os.Environ(), envKey+"="+tree)
	child.Stderr = os.Stderr
	stdin, err := child.StdinPipe()
	if err != nil {
		t.Fatal(err)
	}
	defer stdin.Close()
	output, err := child.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err = child.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		child.Process.Kill()
		child.Wait()
	}()
	if marker := bufio.NewScanner(output); !marker.Scan() || marker.Text() != "locked" {
		t.Fatal("publisher did not hold the target lock")
	}
	done := make(chan error, 1)
	go func() {
		_, err := b.materialize(target, files)
		done <- err
	}()
	select {
	case err := <-done:
		t.Fatalf("materialization finished while another process held the cold target: %v", err)
	case <-time.After(100 * time.Millisecond):
	}
	if err := child.Process.Kill(); err != nil {
		t.Fatal(err)
	}
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(15 * time.Second):
		t.Fatal("abandoned lock prevented publication")
	}
	data, err := os.ReadFile(filepath.Join(tree, filepath.FromSlash(target.Entry)))
	if err != nil || string(data) != "library-data" {
		t.Fatalf("incomplete published target: %q, %v", data, err)
	}
}
