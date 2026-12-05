package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestInspectNativeContractForDifferentArchitecture(t *testing.T) {
	arch := "amd64"
	if runtime.GOARCH == arch {
		arch = "arm64"
	}
	const examples = "example sql.window_is_null(0, \"\") == 1\n"
	hash := fmt.Sprintf("%x", sha256.Sum256([]byte("app source")))
	body, err := json.Marshal(nativeContract{hash, []byte(examples)})
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		entry               string
		executable, damaged bool
		wantError           string
	}{
		{entry: "@bir"},
		{entry: "@bir", damaged: true, wantError: "checksum mismatch"},
		{entry: "app", executable: true},
		{entry: "app", executable: true, damaged: true, wantError: "checksum mismatch"},
		{entry: "app", wantError: "expected a native application entry"},
	} {
		dir := t.TempDir()
		cache := filepath.Join(dir, "runtime-cache")
		t.Setenv("BPACK_CACHE", cache)
		var data bytes.Buffer
		z := zip.NewWriter(&data)
		target := bundleTarget{OS: "linux", Arch: arch, Entry: tc.entry}
		programPath := "app"
		if tc.entry == "@bir" {
			programPath = "program.bir"
			target.Args = []string{programPath}
		}
		for _, file := range []struct {
			path string
			data []byte
		}{{programPath, []byte("not executable by this test")}, {nativeContractPath, body}} {
			digest := fmt.Sprintf("%x", sha256.Sum256(file.data))
			member, err := z.Create("blobs/" + digest)
			if err != nil {
				t.Fatal(err)
			}
			if tc.damaged && file.path == nativeContractPath {
				file.data = append([]byte(nil), file.data...)
				file.data[0] = ' '
			}
			if _, err := member.Write(file.data); err != nil {
				t.Fatal(err)
			}
			target.Files = append(target.Files, bundleFile{Path: file.path, Size: int64(len(file.data)), SHA256: digest, Executable: tc.executable && file.path == "app"})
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
		path := filepath.Join(dir, "delivery.hive")
		if err = os.WriteFile(path, data.Bytes(), 0444); err != nil {
			t.Fatal(err)
		}
		var out bytes.Buffer
		err = inspectNativeContract(path, "", &out)
		if tc.wantError != "" {
			if err == nil || !strings.Contains(err.Error(), tc.wantError) || out.Len() != 0 {
				t.Fatalf("damaged contract produced %q, %v", out.String(), err)
			}
		} else {
			var report map[string]string
			if err != nil || json.Unmarshal(out.Bytes(), &report) != nil ||
				report["edition"] != "0.38" || report["target"] != "linux/"+arch ||
				report["application_sha256"] != hash || report["examples"] != examples {
				t.Fatalf("reported %q, %v", out.String(), err)
			}
		}
		verifiedHash := fmt.Sprintf("%x", sha256.Sum256(data.Bytes()))
		var pinned bytes.Buffer
		pinErr := inspectNativeContract(path, verifiedHash, &pinned)
		if !bytes.Equal(out.Bytes(), pinned.Bytes()) ||
			(err == nil) != (pinErr == nil) ||
			(err != nil && err.Error() != pinErr.Error()) {
			t.Fatalf("receipt changed inspection: %q, %v", pinned.String(), pinErr)
		}
		pinned.Reset()
		wrongHash := strings.Repeat("0", 64)
		if wrongErr := inspectNativeContract(path, wrongHash, &pinned); wrongErr == nil ||
			!strings.Contains(wrongErr.Error(), "SHA-256 mismatch") || pinned.Len() != 0 {
			t.Fatalf("unmatched receipt produced output: %q, %v", pinned.String(), wrongErr)
		}
		if _, err = os.Stat(cache); !os.IsNotExist(err) {
			t.Fatalf("inspect touched runtime cache: %v", err)
		}
	}
}
