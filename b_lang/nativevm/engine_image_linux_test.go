package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

// Install a new file under the old name after exec, before loading Comb.
// Both startup and child validation must still use the launched image.
func TestEngineImageSurvivesReplacement(t *testing.T) {
	const key = "BEE_ENGINE_IMAGE_TEST"
	if path := os.Getenv(key); path != "" {
		self, err := os.Stat("/proc/self/exe")
		if err != nil {
			t.Fatal(err)
		}
		if installed, err := os.Stat(path); err != nil || !os.SameFile(self, installed) {
			t.Fatal("expected a private test copy")
		}
		if err := os.WriteFile(path+".next", []byte("new release"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := os.Rename(path+".next", path); err != nil {
			t.Fatal(err)
		}
		if status := run(); status != 0 {
			t.Fatalf("embedded program exited %d", status)
		}
		engine, err := runningEnginePath()
		if err != nil {
			t.Fatal(err)
		}
		if err := exec.Command(engine, "-test.run=^$").Run(); err != nil {
			t.Fatal(err)
		}
		return
	}
	self, err := os.Open("/proc/self/exe")
	if err != nil {
		t.Fatal(err)
	}
	defer self.Close()
	path := filepath.Join(t.TempDir(), "runner")
	if err := pack(self, []byte(`{"schema":"bir","version":2,"statements":[]}`), path); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(path, "-test.run=^TestEngineImageSurvivesReplacement$")
	cmd.Env = append(os.Environ(), key+"="+path)
	if output, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, output)
	}
}
