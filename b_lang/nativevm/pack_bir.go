package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
)

func pureBundle(raw []byte, edition string) ([]byte, error) {
	const entry = "program.bir"
	hash := sha256.Sum256(raw)
	digest := hex.EncodeToString(hash[:])
	manifest := bundleManifest{
		Format: "bpack", Version: 1, Edition: edition, ExternalRequirements: []string{},
		Targets: []bundleTarget{{
			OS: "any", Arch: "any", Entry: "@bir", Args: []string{entry},
			Files: []bundleFile{{Path: entry, SHA256: digest, Size: int64(len(raw))}},
		}},
	}
	var out bytes.Buffer
	archive := zip.NewWriter(&out)
	header, err := archive.Create("bpack.json")
	if err != nil {
		return nil, err
	}
	if err = json.NewEncoder(header).Encode(manifest); err != nil {
		return nil, err
	}
	blob, err := archive.Create("blobs/" + digest)
	if err != nil {
		return nil, err
	}
	if _, err = blob.Write(raw); err != nil {
		return nil, err
	}
	if err = archive.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}
