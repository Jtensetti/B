package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
)

const publicationFormat = "bee-hive-publication-v1"
const maxPublicationReceiptV1 = 4096
const maxPublicationReceipt = 1 << 20
const publicationUsage = "bvm run|verify --publication SHA256=RECEIPT.json [--baseline] FILE"

type hivePublication struct {
	Format     string           `json:"format"`
	Engine     string           `json:"engine_sha256"`
	Baseline   string           `json:"baseline_sha256"`
	Delivery   string           `json:"hive_sha256"`
	Cases      string           `json:"cases_file_sha256"`
	Count      int              `json:"case_count"`
	Edition    string           `json:"edition"`
	Target     string           `json:"target"`
	Standalone bool             `json:"standalone"`
	Renewal    *renewalEvidence `json:"renewal,omitempty"`
}

// Authenticate the exact receipt bytes before interpreting them. Accept only
// the canonical object emitted at publication, so duplicate, misspelled and
// case-folded keys cannot silently change which release is selected.
func readPublicationData(spec string) (*hivePublication, error) {
	pin, path, ok := strings.Cut(spec, "=")
	pin = strings.ToLower(pin)
	if !ok || path == "" || !validHash(pin) {
		return nil, errors.New(publicationUsage)
	}
	info, err := os.Stat(path)
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || info.Size() > maxPublicationReceipt {
		return nil, errors.New("expected a regular publication receipt of at most 1 MiB")
	}
	file, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err = file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxPublicationReceipt {
		return nil, errors.New("expected a regular publication receipt of at most 1 MiB")
	}
	data, err := io.ReadAll(io.LimitReader(file, maxPublicationReceipt+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxPublicationReceipt || fmt.Sprintf("%x", sha256.Sum256(data)) != pin {
		return nil, errors.New("publication receipt SHA-256 mismatch")
	}
	var r hivePublication
	if json.Unmarshal(data, &r) != nil || !r.validVersion(len(data)) || !validHash(r.Engine) ||
		!validHash(r.Baseline) || !validHash(r.Delivery) || !validHash(r.Cases) ||
		r.Count < 1 || r.Count > 8 || strings.TrimSpace(r.Edition) == "" || r.Target == "" {
		return nil, errors.New("invalid publication receipt")
	}
	canonical, err := json.Marshal(r)
	if err != nil || !bytes.Equal(bytes.TrimSpace(data), canonical) {
		return nil, errors.New("noncanonical publication receipt")
	}
	return &r, nil
}

// Running or verifying a delivery still requires its exact engine. Only the
// renewal command can consume historical evidence without the former engine.
func readPublication(spec string, engine *os.File) (*hivePublication, error) {
	r, err := readPublicationData(spec)
	if err != nil {
		return nil, err
	}
	if err := verifyFileDigest(engine, r.Engine); err != nil {
		return nil, fmt.Errorf("publication engine: %w", err)
	}
	return r, nil
}

func (r *hivePublication) checkManifest(m *bundleManifest) error {
	if len(m.Targets) != 1 || r.Edition != m.Edition || r.Target != m.Targets[0].OS+"/"+m.Targets[0].Arch {
		return errors.New("publication edition or target mismatch")
	}
	if r.Renewal != nil {
		return r.Renewal.checkManifest(m, r.Standalone)
	}
	return nil
}

func usePublication(args []string, engine *os.File) (int, error) {
	if len(args) < 4 {
		return 1, errors.New(publicationUsage)
	}
	verify := args[0] == "verify"
	baseline := args[3] == "--baseline"
	files := args[3:]
	if baseline {
		files = files[1:]
	}
	if len(files) == 0 || (verify && len(files) != 1) {
		return 1, errors.New(publicationUsage)
	}
	receipt, err := readPublication(args[2], engine)
	if err != nil {
		return 1, err
	}
	digest := receipt.Delivery
	if baseline {
		if receipt.Renewal != nil && receipt.Renewal.Parent != "" {
			return 1, errors.New("renewal does not authorize the superseded baseline")
		}
		digest = receipt.Baseline
	}
	if !verify {
		if receipt.Renewal != nil && len(files) != 1 {
			return 1, errors.New("renewable publication does not authorize extra program arguments")
		}
		if receipt.Standalone || !bundlePath(files[0]) {
			return 1, errors.New("run requires a Hive archive; use verify for standalone publications")
		}
		return runPinnedHive(files[0], digest, files[1:], receipt)
	}
	manifest, count, err := inspectHiveManifest(files[0], true, receipt.Standalone, digest)
	if err != nil {
		return 1, err
	}
	if err := receipt.checkManifest(manifest); err != nil {
		return 1, err
	}
	return 0, printInspection(files[0], true, receipt.Standalone, count, manifest, nil)
}
