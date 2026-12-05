package main

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func readLaunchRecord(t *testing.T, cache, archive string) *launchRecord {
	t.Helper()
	abs, _ := filepath.Abs(archive)
	raw, err := os.ReadFile(launchRecordPath(cache, abs))
	if err != nil {
		t.Fatal(err)
	}
	r, err := decodeLaunchRecord(raw)
	if err != nil {
		t.Fatal(err)
	}
	return r
}

func TestPreparePrimesHostedLaunchWithoutExecuting(t *testing.T) {
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	archive := writeTestBundle(t, []byte("not an executable"), runtime.GOOS, "bin/client")
	if err := prepareBundle(archive, nil, ""); err != nil {
		t.Fatal(err)
	}
	if _, _, err := archiveStamp(archive); err != nil {
		t.Skipf("no file identity on this platform: %v", err)
	}
	r := readLaunchRecord(t, cache, archive)
	if r.Entry != filepath.Join(r.Root, "bin", "client") || !r.unchanged() {
		t.Fatalf("installation did not prepare the native entry: %+v", r)
	}
	if err := os.Remove(r.Entry); err != nil {
		t.Fatal(err)
	}
	if r.unchanged() || prepareBundle(archive, nil, "") == nil {
		t.Fatal("installation accepted an incomplete cached target")
	}
}

func TestNewTargetLaunchKeepsVerifiedFileIdentity(t *testing.T) {
	if runtime.GOOS != "linux" && runtime.GOOS != "darwin" {
		t.Skip("staged file stamps are collected on Linux and macOS")
	}
	b, target := newTestBundle(t, "original", runtime.GOOS)
	files, err := b.validateFiles(target)
	if err != nil {
		t.Fatal(err)
	}
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	root, verified, err := b.materializeWithStamps(target, files)
	if err != nil {
		t.Fatal(err)
	}
	if verified[target.Entry] == (fileStamp{}) {
		t.Fatal("new target did not return a verified entry stamp")
	}
	entry := filepath.Join(root, filepath.FromSlash(target.Entry))
	b.rememberLaunchWithStamps(root, entry, nil, files, verified)
	if r := readLaunchRecord(t, cache, b.zip.Name()); !r.unchanged() {
		t.Fatal("publishing the target invalidated its staged file stamps")
	}

	existing, checked, err := b.materializeWithStamps(target, files)
	if err != nil || existing != root || checked[target.Entry] != verified[target.Entry] {
		t.Fatalf("reopened cached target lost its verified entry stamp: %v, %v", checked, err)
	}

	// A file modified after staging must not get a newly trusted stamp when
	// the launch record is created. The complete launch path rejects it.
	time.Sleep(10 * time.Millisecond)
	if err = os.Chmod(entry, 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(entry, []byte("modified"), 0700); err != nil {
		t.Fatal(err)
	}
	b.rememberLaunchWithStamps(existing, entry, nil, files, checked)
	if r := readLaunchRecord(t, cache, b.zip.Name()); r.unchanged() {
		t.Fatal("launch record accepted a changed file's identity")
	}
	if _, ok, err := warmLaunch(b.zip.Name(), nil); ok || err != nil {
		t.Fatalf("warm launch did not fall back: %v, %v", ok, err)
	}
	if _, _, err = b.materializeWithStamps(target, files); err == nil {
		t.Fatal("changed target accepted by full validation")
	}
}

func TestLaunchRecordDetectsChangedAddedAndReplacedFiles(t *testing.T) {
	if _, _, err := archiveStamp("bpack_warm_test.go"); err != nil {
		t.Skipf("no file identity on this platform: %v", err)
	}
	b, target := newTestBundle(t, "original", runtime.GOOS)
	files, err := b.validateFiles(target)
	if err != nil {
		t.Fatal(err)
	}
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	root, err := b.materialize(target, files)
	if err != nil {
		t.Fatal(err)
	}
	entry := filepath.Join(root, filepath.FromSlash(target.Entry))
	b.rememberLaunch(root, entry, []string{"x"}, files)
	r := readLaunchRecord(t, cache, b.zip.Name())
	if r.Root != root || r.Entry != entry || len(r.Args) != 1 || len(r.Paths) != 3 || !r.unchanged() {
		stamps, err := treeStamps(root, r.Paths)
		t.Fatalf("unexpected record %+v for root %q, entry %q; reread %v, %v", r, root, entry, stamps, err)
	}
	if again, err := decodeLaunchRecord(append(mustEncode(t, r), 0)); err == nil || again != nil {
		t.Fatal("trailing data accepted")
	}

	// An extra file changes its directory's identity.
	extra := filepath.Join(root, "bin", "extra")
	if err = os.WriteFile(extra, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if r.unchanged() {
		t.Fatal("added cached file not noticed")
	}
	os.Remove(extra)

	// Rewriting the entry with its old size and time still changes its identity.
	b.rememberLaunch(root, entry, nil, files)
	r = readLaunchRecord(t, cache, b.zip.Name())
	info := mustStat(t, entry)
	time.Sleep(10 * time.Millisecond)
	os.Chmod(entry, 0700)
	if err = os.WriteFile(entry, []byte("modified"), 0700); err != nil {
		t.Fatal(err)
	}
	os.Chmod(entry, info.Mode())
	os.Chtimes(entry, info.ModTime(), info.ModTime())
	if r.unchanged() {
		t.Fatal("rewritten cached file not noticed")
	}
	if _, err = b.materialize(target, files); err == nil {
		t.Fatal("altered cached code accepted by the full path")
	}
}

func TestLaunchRecordSeesWritesThroughAnotherHardLink(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "data")
	alias := filepath.Join(t.TempDir(), "alias")
	if err := os.WriteFile(path, []byte("first"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(path, alias); err != nil {
		t.Skip("filesystem does not support hard links:", err)
	}
	info := mustStat(t, path)
	record := launchRecord{Root: root, Paths: []string{".", "data"}}
	var err error
	if record.Stamps, err = treeStamps(root, record.Paths); err != nil {
		t.Fatal(err)
	}
	if !record.unchanged() {
		t.Fatal("unchanged hard link rejected")
	}
	time.Sleep(10 * time.Millisecond)
	if err := os.WriteFile(alias, []byte("other"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(alias, info.ModTime(), info.ModTime()); err != nil {
		t.Fatal(err)
	}
	if record.unchanged() {
		t.Fatal("write through another hard link not detected")
	}
}

func TestLaunchRecordIgnoresAnotherArchiveAtTheSamePath(t *testing.T) {
	b, target := newTestBundle(t, "original", runtime.GOOS)
	files, _ := b.validateFiles(target)
	cache := t.TempDir()
	t.Setenv("BPACK_CACHE", cache)
	root, err := b.materialize(target, files)
	if err != nil {
		t.Fatal(err)
	}
	b.rememberLaunch(root, filepath.Join(root, "bin", "start"), nil, files)
	b.zip.Close()
	time.Sleep(10 * time.Millisecond)
	raw, _ := os.ReadFile(b.zip.Name())
	replacement := b.zip.Name() + ".new"
	if err = os.WriteFile(replacement, raw, 0600); err != nil {
		t.Fatal(err)
	}
	if err = os.Rename(replacement, b.zip.Name()); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := warmLaunch(b.zip.Name(), nil); ok {
		t.Fatal("record reused for a replaced archive")
	}
	// A slow publisher finishes after the owner has replaced the pathname.
	b.rememberLaunch(root, filepath.Join(root, "bin", "start"), nil, files)
	if _, ok, _ := warmLaunch(b.zip.Name(), nil); ok {
		t.Fatal("late record bound an old target to the new archive")
	}
}

func mustStat(t *testing.T, name string) os.FileInfo {
	t.Helper()
	info, err := os.Lstat(name)
	if err != nil {
		t.Fatal(err)
	}
	return info
}

func mustEncode(t *testing.T, r *launchRecord) []byte {
	t.Helper()
	raw, err := r.encode()
	if err != nil {
		t.Fatal(err)
	}
	return raw
}
