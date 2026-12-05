package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
)

const replacePortableOnly = "library replacement requires a compact or single-program portable Bee Hive"

// Read a verified portable ZIP Comb without extracting any files or starting its client.
func readZipReplacementHive(file *os.File) (*program, *bundleManifest, error) {
	src, err := openBundleFile(file)
	if err != nil {
		return nil, nil, err
	}
	if len(src.manifest.Targets) != 1 || len(src.members) != 2 {
		return nil, nil, errors.New(replacePortableOnly)
	}
	target := &src.manifest.Targets[0]
	if target.OS != "any" || target.Arch != "any" || target.Entry != "@bir" {
		return nil, nil, errors.New(replacePortableOnly)
	}
	files, err := src.validateFiles(target)
	if err != nil {
		return nil, nil, err
	}
	entry := files[target.Args[0]]
	if len(files) != 1 || entry.Executable || entry.Size <= 0 || entry.Size > maxCompactBIR {
		return nil, nil, errors.New(replacePortableOnly)
	}
	// Unlike a reader, a writer must not silently discard future manifest fields.
	header, err := src.members["bpack.json"].Open()
	if err != nil {
		return nil, nil, err
	}
	defer header.Close()
	decoder := json.NewDecoder(io.LimitReader(header, (16<<20)+1))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&src.manifest); err != nil {
		return nil, nil, fmt.Errorf("cannot preserve Hive manifest: %w", err)
	}
	var raw bytes.Buffer
	if err := src.writeBlob(&raw, entry); err != nil {
		return nil, nil, err
	}
	p := loadProgram(raw.Bytes())
	if p.Edition != "" && p.Edition != src.manifest.Edition {
		return nil, nil, errors.New("Comb language edition does not match the Hive")
	}
	return p, &src.manifest, nil
}

func encodeZipReplacementHive(raw []byte, manifest bundleManifest) ([]byte, error) {
	hash := sha256.Sum256(raw)
	target := &manifest.Targets[0]
	target.Files[0].SHA256 = hex.EncodeToString(hash[:])
	target.Files[0].Size = int64(len(raw))
	// The sole payload has been encoded again; its old byte offsets cannot be reused.
	manifest.DeflateRestarts = nil
	return encodePureZIP(raw, manifest, target.Files[0].SHA256)
}
