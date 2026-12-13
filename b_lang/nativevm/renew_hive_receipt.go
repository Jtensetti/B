package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
)

const renewablePublicationFormat = "bee-hive-publication-v2"

// A seed binds the complete launch contract. Each subsequent approval links
// to the exact previous receipt and carries the accumulated revocations.
type renewalEvidence struct {
	Launch         string   `json:"launch_sha256"`
	Parent         string   `json:"previous_receipt_sha256,omitempty"`
	PreviousEngine string   `json:"previous_engine_sha256,omitempty"`
	Denied         []string `json:"deny_sha256,omitempty"`
}

func launchDigest(m *bundleManifest, standalone bool) string {
	t := m.Targets[0]
	// Match check-hive-stdio's exact argument order and set of requirements.
	// Hash the contract so the receipt does not disclose application arguments.
	data, _ := json.Marshal(struct {
		Edition      string   `json:"edition"`
		OS           string   `json:"os"`
		Arch         string   `json:"arch"`
		Standalone   bool     `json:"standalone"`
		Entry        string   `json:"entry"`
		Args         []string `json:"args"`
		Requirements []string `json:"external_requirements"`
	}{m.Edition, t.OS, t.Arch, standalone, t.Entry, append([]string{}, t.Args...), sortedRequirements(m.ExternalRequirements)})
	return fmt.Sprintf("%x", sha256.Sum256(data))
}

func (e *renewalEvidence) denies(digest string) bool {
	_, found := slices.BinarySearch(e.Denied, digest)
	return found
}

func (r *hivePublication) validVersion(size int) bool {
	e := r.Renewal
	if r.Format == publicationFormat {
		return e == nil && size <= maxPublicationReceiptV1
	}
	if r.Format != renewablePublicationFormat || e == nil || !validHash(e.Launch) {
		return false
	}
	if e.Parent == "" {
		return e.PreviousEngine == "" && len(e.Denied) == 0
	}
	if !validHash(e.Parent) || !validHash(e.PreviousEngine) {
		return false
	}
	for i, digest := range e.Denied {
		if !validHash(digest) || (i > 0 && e.Denied[i-1] >= digest) {
			return false
		}
	}
	// A renewal must replace at least one component, revoke any superseded
	// identities and authorize neither a withdrawn engine nor a withdrawn Hive.
	return (r.Baseline != r.Delivery || e.PreviousEngine != r.Engine) &&
		(r.Baseline == r.Delivery || e.denies(r.Baseline)) &&
		(e.PreviousEngine == r.Engine || e.denies(e.PreviousEngine)) &&
		!e.denies(r.Engine) && !e.denies(r.Delivery)
}

func (e *renewalEvidence) checkManifest(m *bundleManifest, standalone bool) error {
	if e.Launch != launchDigest(m, standalone) {
		return errors.New("publication launch contract mismatch")
	}
	for _, member := range m.Targets[0].Files {
		if e.denies(member.SHA256) {
			return fmt.Errorf("denied Hive member SHA-256 %s", member.SHA256)
		}
	}
	return nil
}
