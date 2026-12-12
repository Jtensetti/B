//go:build linux || darwin

package main

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestHiveStdioCancelsOrdinaryChildOnDeadline(t *testing.T) {
	space := t.TempDir()
	stage := filepath.Join(space, "cases")
	if err := os.Mkdir(stage, 0700); err != nil {
		t.Fatal(err)
	}
	output := filepath.Join(space, "late")
	started := filepath.Join(space, "started")
	release := filepath.Join(space, "release")
	t.Setenv("BEE_TEST_CHILD_OUTPUT", output)
	t.Setenv("BEE_TEST_CHILD_STARTED", started)
	t.Setenv("BEE_TEST_CHILD_RELEASE", release)
	helper := filepath.Join(space, "app")
	// Trusted fixture: a normal shell helper waits for a release file,
	// then writes one marker. Its stdout/stderr cannot prolong the check.
	script := `#!/bin/sh
(
  : > "$BEE_TEST_CHILD_STARTED"
  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    if [ -f "$BEE_TEST_CHILD_RELEASE" ]; then
      printf 'late' > "$BEE_TEST_CHILD_OUTPUT"
      exit
    fi
    /bin/sleep 0.05
  done
) </dev/null >/dev/null 2>&1 &
wait
`
	if err := os.WriteFile(helper, []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	f, err := os.Open(helper)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	finished := make(chan error, 1)
	empty := ""
	go func() {
		finished <- runHiveStdioCase(ctx, stage, "", hiveStdioInput{private: f, standalone: true},
			replacementCase{Input: &empty, Output: &empty})
	}()
	startEnd := time.After(4 * time.Second)
	for {
		if _, err := os.Stat(started); err == nil {
			break
		}
		select {
		case err := <-finished:
			t.Fatalf("case stopped before creating its child: %v", err)
		case <-startEnd:
			t.Fatal("case child did not start")
		case <-time.After(5 * time.Millisecond):
		}
	}
	cancel()
	select {
	case err := <-finished:
		if err == nil || !strings.Contains(err.Error(), "exceeded the time limit") {
			t.Fatalf("unexpected case result: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("cancelled case did not return")
	}
	if err := os.WriteFile(release, nil, 0600); err != nil {
		t.Fatal(err)
	}
	time.Sleep(220 * time.Millisecond)
	if _, err := os.Stat(output); !os.IsNotExist(err) {
		t.Fatalf("ordinary child could still write after cancellation: %v", err)
	}
	if entries, err := os.ReadDir(stage); err != nil || len(entries) != 0 {
		t.Fatalf("case workspace not removed: %v %v", entries, err)
	}
}

func TestHiveStdioChecksExitStatusIndependentlyOfDiagnostic(t *testing.T) {
	space := t.TempDir()
	path := filepath.Join(space, "app")
	empty, diagnostic := "", "E_ASSERT: B assertion failed\n"
	for _, test := range []struct {
		stderr, status    string
		wantError, accept bool
	}{
		{diagnostic, "1", true, true},
		{diagnostic, "0", true, false},
		{diagnostic, "2", true, false},
		{"", "1", true, false},
		{"E_ASSERT: changed\n", "1", true, false},
		{diagnostic, "0", false, false},
		{"", "0", false, true},
		{"", "1", false, false},
	} {
		row := replacementCase{Input: &empty, Output: &empty}
		if test.wantError {
			row.Stderr = &diagnostic
		}
		script := "#!/bin/sh\nprintf '%s' '" + test.stderr + "' >&2\nexit " + test.status + "\n"
		if err := os.WriteFile(path, []byte(script), 0700); err != nil {
			t.Fatal(err)
		}
		file, err := os.Open(path)
		if err != nil {
			t.Fatal(err)
		}
		job := hiveStdioInput{private: file, standalone: true}
		err = runHiveStdioCase(context.Background(), space, "", job, row)
		file.Close()
		if (err == nil) != test.accept {
			t.Errorf("case %#v got %v", test, err)
		}
	}
}
