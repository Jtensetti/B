package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestReadOnlyParallelVerificationChecksEveryDistinctBlob(t *testing.T) {
	defer runtime.GOMAXPROCS(runtime.GOMAXPROCS(4))
	for _, changed := range []bool{false, true} {
		dir := t.TempDir()
		path := filepath.Join(dir, "delivery.hive")
		cache := filepath.Join(dir, "cache")
		t.Setenv("BPACK_CACHE", cache)
		f, err := os.Create(path)
		if err != nil {
			t.Fatal(err)
		}
		writer := zip.NewWriter(f)
		var files []bundleFile
		for i := range 3 {
			raw := []byte(strings.Repeat(string(byte('a'+i)), 2<<20))
			hash := sha256.Sum256(raw)
			spec := bundleFile{
				Path: fmt.Sprintf("application-%d", i), Size: int64(len(raw)), SHA256: hex.EncodeToString(hash[:]), Executable: i == 0,
			}
			entry, err := writer.CreateHeader(&zip.FileHeader{Name: "blobs/" + spec.SHA256, Method: zip.Store})
			if err != nil {
				t.Fatal(err)
			}
			if changed && i == 2 {
				raw[0] = 'Z' // ZIP CRC remains correct; content address does not.
			}
			if _, err := entry.Write(raw); err != nil {
				t.Fatal(err)
			}
			files = append(files, spec)
		}
		manifest, err := writer.Create("bpack.json")
		if err != nil {
			t.Fatal(err)
		}
		if err = json.NewEncoder(manifest).Encode(bundleManifest{Format: "bpack", Version: 1, Edition: "0.38", Targets: []bundleTarget{
			{OS: "linux", Arch: "amd64", Entry: files[0].Path, Files: files},
			{OS: "linux", Arch: "arm64", Entry: files[0].Path, Files: files},
		}}); err != nil {
			t.Fatal(err)
		}
		if err = writer.Close(); err != nil {
			t.Fatal(err)
		}
		if err = f.Close(); err != nil {
			t.Fatal(err)
		}
		_, count, err := inspectHiveManifest(path, true, false, "")
		if changed {
			if err == nil || !strings.Contains(err.Error(), "checksum mismatch: application-2") {
				t.Fatalf("changed blob was not rejected: %v", err)
			}
		} else if err != nil || count != 3 {
			t.Fatalf("verification counted %d: %v", count, err)
		}
		if _, err := os.Stat(cache); !os.IsNotExist(err) {
			t.Fatalf("verification touched runtime cache: %v", err)
		}
	}
}
