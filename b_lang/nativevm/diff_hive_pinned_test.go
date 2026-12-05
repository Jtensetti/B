package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"os"
	"runtime"
	"strings"
	"testing"
)

func TestHiveDiffRequiresExactReceiptsOnEachSide(t *testing.T) {
	test := func(t *testing.T, before, after string, opts hiveDiffOptions) {
		for _, path := range []string{before, after} {
			p, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			hash := fmt.Sprintf("%x", sha256.Sum256(p))
			if path == before {
				opts.beforeDigest = hash
			} else {
				opts.afterDigest = hash
			}
		}
		var expected, actual bytes.Buffer
		if err := diffHiveLayers(before, after, opts.nested, &expected); err != nil {
			t.Fatal(err)
		}
		if err := diffHiveWithOptions(before, after, opts, &actual); err != nil || actual.String() != expected.String() {
			t.Fatalf("pinned report differs: %s, %v", actual.String(), err)
		}
		for _, side := range []string{"before", "after"} {
			wrong := opts
			if side == "before" {
				wrong.beforeDigest = opts.afterDigest
			} else {
				wrong.afterDigest = opts.beforeDigest
			}
			actual.Reset()
			err := diffHiveWithOptions(before, after, wrong, &actual)
			if err == nil || !strings.Contains(err.Error(), side+" Hive: Hive SHA-256 mismatch") || actual.Len() != 0 {
				t.Fatalf("unapproved %s delivery gave a report: %s, %v", side, actual.String(), err)
			}
		}
	}
	t.Run("ordinary", func(t *testing.T) {
		test(t, writeTestBundle(t, []byte("approved"), runtime.GOOS, "bin/client"),
			writeTestBundle(t, []byte("replacement"), runtime.GOOS, "bin/client"), hiveDiffOptions{})
	})
	t.Run("embedded", func(t *testing.T) {
		test(t, testRecoveredHive(t, "previous"), testRecoveredHive(t, "replacement"), hiveDiffOptions{nested: true})
	})
}

func TestHiveDiffReceiptFlagsRejectMalformedOrRepeatedReceipts(t *testing.T) {
	digest := strings.Repeat("A", 64)
	var options hiveDiffOptions
	a, b, good := options.parse([]string{"--expect-after-sha256", digest, "--embedded-native", "old.hive", "new.hive"})
	if !good || a != "old.hive" || b != "new.hive" || !options.nested || options.afterDigest != strings.ToLower(digest) {
		t.Fatal("valid pinned embedded diff did not parse")
	}
	for _, args := range [][]string{
		{"--expect-before-sha256", "invalid", "old.hive", "new.hive"},
		{"--expect-after-sha256", digest, "--expect-after-sha256", digest, "old.hive", "new.hive"},
		{"--expect-before-sha256", "old.hive", "new.hive"},
	} {
		var options hiveDiffOptions
		if _, _, valid := options.parse(args); valid {
			t.Fatalf("invalid receipt flags accepted: %v", args)
		}
	}
}
