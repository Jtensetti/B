package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestIndependentShare(t *testing.T) {
	work := [][]bundleFile{
		{{Size: 12 << 20}, {Size: 12 << 20}}, // second path is a hard-link alias
		{{Size: 12 << 20}},
	}
	if got := independentShare(work, 2); got != 12<<20 {
		t.Fatalf("balanced two-worker budget = %d", got)
	}
	if got := independentShare(work, 4); got != 6<<20 {
		t.Fatalf("spare CPUs budget = %d", got)
	}
	if got := independentShare(work[:1], 2); got != 6<<20 {
		t.Fatalf("dominant member budget = %d", got)
	}
	work[1][0].Size = math.MaxInt64
	if got := independentShare(work, 2); got != math.MaxInt64 {
		t.Fatalf("overflow = %d", got)
	}
}

// Repack a modified byte with a fresh ZIP CRC and the original manifest.
// Neither the shared CPU path nor the pipelined path may publish that target.
func TestStoredTargetVerification(t *testing.T) {
	old := runtime.GOMAXPROCS(0)
	defer runtime.GOMAXPROCS(old)
	for _, cpus := range []int{1, 2, 4} {
		for _, damage := range []bool{false, true} {
			t.Run(fmt.Sprintf("cpus=%d/damaged=%t", cpus, damage), func(t *testing.T) {
				runtime.GOMAXPROCS(cpus)
				root := t.TempDir()
				t.Setenv("BPACK_CACHE", filepath.Join(root, "cache"))
				target := bundleTarget{OS: runtime.GOOS, Arch: runtime.GOARCH, Entry: "app"}
				var raw bytes.Buffer
				z := zip.NewWriter(&raw)
				for i, path := range []string{"app", "data"} {
					body := bytes.Repeat([]byte{byte(i + 1)}, (1<<20)+13)
					hash := fmt.Sprintf("%x", sha256.Sum256(body))
					target.Files = append(target.Files, bundleFile{Path: path, SHA256: hash, Size: int64(len(body)), Executable: i == 0})
					if damage && i == 1 {
						body[len(body)-1] ^= 1
					}
					dst, err := z.CreateHeader(&zip.FileHeader{Name: "blobs/" + hash, Method: zip.Store})
					if err != nil {
						t.Fatal(err)
					}
					if _, err = dst.Write(body); err != nil {
						t.Fatal(err)
					}
				}
				manifest, err := z.Create("bpack.json")
				if err != nil {
					t.Fatal(err)
				}
				if err = json.NewEncoder(manifest).Encode(bundleManifest{Format: "bpack", Version: 1, Edition: "0.38", Targets: []bundleTarget{target}}); err != nil {
					t.Fatal(err)
				}
				if err = z.Close(); err != nil {
					t.Fatal(err)
				}
				file := filepath.Join(root, "data.hive")
				if err = os.WriteFile(file, raw.Bytes(), 0600); err != nil {
					t.Fatal(err)
				}
				b, err := openBundle(file)
				if err != nil {
					t.Fatal(err)
				}
				defer b.release()
				files, err := b.validateFiles(&target)
				if err != nil {
					t.Fatal(err)
				}
				tree, err := b.materialize(&target, files)
				if damage {
					if err == nil || !strings.Contains(err.Error(), "checksum mismatch: data") {
						t.Fatalf("wrong failure: %v", err)
					}
					entries, err := os.ReadDir(filepath.Join(root, "cache", "targets"))
					if err != nil {
						t.Fatal(err)
					}
					for _, e := range entries {
						if e.IsDir() {
							t.Fatalf("published invalid target or abandoned stage: %s", e.Name())
						}
					}
					return
				}
				if err != nil {
					t.Fatal(err)
				}
				for _, spec := range files {
					ok, err := fileDigestOK(filepath.Join(tree, spec.Path), spec)
					if !ok || err != nil {
						t.Fatalf("%s: %v %v", spec.Path, ok, err)
					}
				}
			})
		}
	}
}
