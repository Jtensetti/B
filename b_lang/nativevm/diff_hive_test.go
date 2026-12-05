package main

import (
	"bytes"
	"encoding/json"
	"os"
	"runtime"
	"testing"
)

func TestHiveDiffReportsOnlyVerifiedPayloadChanges(t *testing.T) {
	old := writeTestBundle(t, []byte("first delivery"), runtime.GOOS, "bin/client")
	next := writeTestBundle(t, []byte("second delivery"), runtime.GOOS, "bin/client")
	var out bytes.Buffer
	if err := diffHive(old, next, &out); err != nil {
		t.Fatal(err)
	}
	var report hiveDiff
	if err := json.Unmarshal(out.Bytes(), &report); err != nil {
		t.Fatal(err)
	}
	if len(report.Targets) != 1 || report.Targets[0].Status != "changed" || report.Targets[0].Start != nil ||
		len(report.Targets[0].Files) != 1 || report.Targets[0].Files[0].Path != "bin/client" ||
		report.Targets[0].Files[0].Before.SHA256 == report.Targets[0].Files[0].After.SHA256 {
		t.Fatalf("unexpected report: %s", out.Bytes())
	}
	out.Reset()
	if err := diffHive(old, old, &out); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil || len(report.Targets) != 0 {
		t.Fatalf("identical manifest: %s, %v", out.Bytes(), err)
	}
	out.Reset()
	if err := os.WriteFile(next, []byte("not a Hive"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := diffHive(old, next, &out); err == nil || out.Len() != 0 {
		t.Fatalf("invalid Hive gave a report: %s, %v", out.Bytes(), err)
	}
}

func TestHiveDiffIncludesEntryModeRequirementsAndPlatformChanges(t *testing.T) {
	a := bundleTarget{OS: "linux", Arch: "amd64", Entry: "bin/client", Args: []string{"old"},
		Files: []bundleFile{{Path: "bin/client", SHA256: "same", Size: 1, Executable: true}, {Path: "z", SHA256: "same", Size: 1}}}
	b := a
	b.Args = []string{"new"}
	b.Files = []bundleFile{{Path: "bin/client", SHA256: "same", Size: 1, Executable: true}, {Path: "z", SHA256: "same", Size: 1, Executable: true}}
	old := &bundleManifest{Edition: "0.37", ExternalRequirements: []string{"old service"}, Targets: []bundleTarget{a}}
	next := &bundleManifest{Edition: "0.38", ExternalRequirements: []string{"new service"},
		Targets: []bundleTarget{{OS: "windows", Arch: "amd64", Entry: "client.exe"}, b}}
	diff, err := compareHiveManifests(old, next)
	if err != nil || diff.Edition == nil || diff.Edition.After != "0.38" || diff.Requirements == nil || diff.Requirements.Before[0] != "old service" ||
		len(diff.Targets) != 2 || diff.Targets[0].OS != "linux" || diff.Targets[1].Status != "added" {
		t.Fatalf("unexpected report: %+v, %v", diff, err)
	}
	mod := diff.Targets[0]
	if mod.Start == nil || mod.Start.After.Args[0] != "new" || len(mod.Files) != 1 ||
		mod.Files[0].Path != "z" || mod.Files[0].Before.Executable || !mod.Files[0].After.Executable {
		t.Fatalf("missing changed argument or file mode: %+v", mod)
	}
	old.Targets = append(old.Targets, a)
	if _, err := compareHiveManifests(old, next); err == nil {
		t.Fatal("duplicate target accepted")
	}
}
