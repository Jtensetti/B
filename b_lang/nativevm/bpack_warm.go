package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"sort"
)

// A launch record lets a warm start skip the ZIP directory, the manifest and
// the tree walk. It lives in the user's private cache and is trusted only
// while the archive and every cached file and directory keep the identity
// recorded right after full validation. Any difference, including an added
// or removed entry (which changes its directory's stamp), falls back to the
// complete path, which revalidates the tree and writes a new record.
type launchRecord struct {
	Archive fileStamp   `json:"archive"`
	Size    int64       `json:"size"`
	Root    string      `json:"root"`
	Entry   string      `json:"entry"`
	Args    []string    `json:"args"`
	Paths   []string    `json:"-"`
	Stamps  []fileStamp `json:"-"`
}

// Layout: magic, header length, JSON header, path count, then per cached
// path a length-prefixed slash path and its four-word stamp.
const launchMagic = "BLR1"

func (r *launchRecord) encode() ([]byte, error) {
	header, err := json.Marshal(r)
	if err != nil {
		return nil, err
	}
	var b bytes.Buffer
	b.WriteString(launchMagic)
	binary.Write(&b, binary.LittleEndian, uint32(len(header)))
	b.Write(header)
	binary.Write(&b, binary.LittleEndian, uint32(len(r.Paths)))
	for i, p := range r.Paths {
		binary.Write(&b, binary.LittleEndian, uint32(len(p)))
		b.WriteString(p)
		binary.Write(&b, binary.LittleEndian, r.Stamps[i])
	}
	return b.Bytes(), nil
}

func decodeLaunchRecord(raw []byte) (*launchRecord, error) {
	bad := errors.New("invalid launch record")
	take := func(n int) []byte {
		if n < 0 || len(raw) < n {
			return nil
		}
		v := raw[:n]
		raw = raw[n:]
		return v
	}
	word := func() int {
		v := take(4)
		if v == nil {
			return -1
		}
		return int(binary.LittleEndian.Uint32(v))
	}
	if string(take(4)) != launchMagic {
		return nil, bad
	}
	header := take(word())
	var r launchRecord
	if header == nil || json.Unmarshal(header, &r) != nil {
		return nil, bad
	}
	n := word()
	if n < 0 || n > len(raw)/36 {
		return nil, bad
	}
	r.Paths = make([]string, n)
	r.Stamps = make([]fileStamp, n)
	for i := 0; i < n; i++ {
		p := take(word())
		s := take(32)
		if p == nil || s == nil {
			return nil, bad
		}
		r.Paths[i] = string(p)
		for j := range r.Stamps[i] {
			r.Stamps[i][j] = binary.LittleEndian.Uint64(s[8*j:])
		}
	}
	if len(raw) != 0 {
		return nil, bad
	}
	return &r, nil
}

// unchanged reports whether every recorded path still has its stamp.
func (r *launchRecord) unchanged() bool {
	stamps, err := treeStamps(r.Root, r.Paths)
	if err != nil || len(stamps) != len(r.Stamps) {
		return false
	}
	for i := range stamps {
		if stamps[i] != r.Stamps[i] {
			return false
		}
	}
	return true
}

func launchRecordPath(cache, archive string) string {
	return filepath.Join(cache, "launch", fmt.Sprintf("%x", sha256.Sum256([]byte(archive))))
}

func (b *bundle) rememberLaunch(root, entry string, args []string, files map[string]bundleFile) {
	b.rememberLaunchWithStamps(root, entry, args, files, nil)
}

func (b *bundle) rememberLaunchWithStamps(root, entry string, args []string, files map[string]bundleFile, verified validationRecord) {
	// Bind the record to the file descriptor used to read the manifest. The
	// owner may have replaced its pathname while this target was materializing.
	if b.stamp == (fileStamp{}) {
		return
	}
	archive, err := filepath.Abs(b.zip.Name())
	if err != nil {
		return
	}
	cache, err := bundleCache(false)
	if err != nil {
		return
	}
	names := map[string]bool{".": true}
	for name := range files {
		names[name] = true
		for d := path.Dir(name); !names[d]; d = path.Dir(d) {
			names[d] = true
		}
	}
	record := launchRecord{Archive: b.stamp, Size: b.size, Root: root, Entry: entry, Args: args}
	for name := range names {
		record.Paths = append(record.Paths, name)
	}
	sort.Strings(record.Paths)
	if record.Stamps, err = launchStamps(root, record.Paths, verified); err != nil {
		return
	}
	dir := filepath.Join(cache, "launch")
	if makeDirectory(dir) != nil {
		return
	}
	raw, err := record.encode()
	if err != nil {
		return
	}
	f, err := os.CreateTemp(dir, ".launch-*")
	if err != nil {
		return
	}
	defer os.Remove(f.Name())
	_, err = f.Write(raw)
	if closeErr := f.Close(); err == nil && closeErr == nil {
		os.Rename(f.Name(), launchRecordPath(cache, archive))
	}
}

// A freshly published POSIX tree already has file stamps from its verified
// staging directory. Renaming that directory does not change its children's
// identity, so only look up paths not stamped there (notably directories).
// Use the original stamps even if another link has since changed an inode:
// the warm launch must then fall back, not accept a newly observed stamp.
// Windows provides no staged stamps and still enumerates the complete tree.
func launchStamps(root string, paths []string, verified validationRecord) ([]fileStamp, error) {
	if len(verified) == 0 {
		return treeStamps(root, paths)
	}
	stamps := make([]fileStamp, len(paths))
	var missing []string
	var indexes []int
	for i, path := range paths {
		if stamps[i] = verified[path]; stamps[i] == (fileStamp{}) {
			missing = append(missing, path)
			indexes = append(indexes, i)
		}
	}
	fresh, err := treeStamps(root, missing)
	if err != nil {
		return nil, err
	}
	for i, index := range indexes {
		stamps[index] = fresh[i]
	}
	return stamps, nil
}

// warmLaunch starts a package whose cached target is unchanged since it was
// last fully validated. It reports false when the complete path must run.
func warmLaunch(archive string, extra []string) (int, bool, error) {
	archive, err := filepath.Abs(archive)
	if err != nil {
		return 0, false, nil
	}
	cache, err := bundleCache(false)
	if err != nil {
		return 0, false, nil
	}
	raw, err := os.ReadFile(launchRecordPath(cache, archive))
	if err != nil {
		return 0, false, nil
	}
	record, err := decodeLaunchRecord(raw)
	if err != nil || record.Archive == (fileStamp{}) {
		return 0, false, nil
	}
	archived, size, err := archiveStamp(archive)
	if err != nil || record.Archive != archived ||
		record.Size != size || !record.unchanged() {
		return 0, false, nil
	}
	code, err := launchBundle(record.Root, record.Entry, append(append([]string{}, record.Args...), extra...), nil)
	return code, true, err
}
