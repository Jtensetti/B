package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"slices"
)

func pureManifest(size int64, digest, edition string) bundleManifest {
	const entry = "program.bir"
	return bundleManifest{
		Format: "bpack", Version: 1, Edition: edition, ExternalRequirements: []string{},
		Targets: []bundleTarget{{OS: "any", Arch: "any", Entry: "@bir", Args: []string{entry},
			Files: []bundleFile{{Path: entry, SHA256: digest, Size: size}}}},
	}
}

func pureBundle(raw []byte, edition string, marked bool, requirements []string) ([]byte, error) {
	if len(requirements) == 0 && marked && len(raw) <= maxCompactBIR {
		return encodeCompact(raw)
	}
	hash := sha256.Sum256(raw)
	digest := hex.EncodeToString(hash[:])
	manifest := pureManifest(int64(len(raw)), digest, edition)
	if len(requirements) > 0 {
		slices.Sort(requirements)
		manifest.ExternalRequirements = slices.Compact(requirements)
	}
	return encodePureZIP(raw, manifest, digest)
}

func encodePureZIP(raw []byte, manifest bundleManifest, digest string) ([]byte, error) {
	metadata, err := json.Marshal(manifest)
	if err != nil {
		return nil, err
	}
	if len(metadata)+1 > 16<<20 {
		return nil, errors.New("Hive manifest exceeds the bpack v1 limit")
	}
	var out bytes.Buffer
	archive := zip.NewWriter(&out)
	header, err := archive.Create("bpack.json")
	if err != nil {
		return nil, err
	}
	if _, err = header.Write(append(metadata, '\n')); err != nil {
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
