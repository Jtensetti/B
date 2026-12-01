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
	"runtime"
	"sort"
	"sync"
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
	workers := min(runtime.GOMAXPROCS(0), 8, 1+len(r.Paths)/64)
	var mu sync.Mutex
	ok := true
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			for i := w; i < len(r.Paths); i += workers {
				st, err := os.Lstat(filepath.Join(r.Root, filepath.FromSlash(r.Paths[i])))
				if err != nil || cacheStamp(st) != r.Stamps[i] {
					mu.Lock()
					ok = false
					mu.Unlock()
					return
				}
			}
		}(w)
	}
	wg.Wait()
	return ok
}

func launchRecordPath(cache, archive string) string {
	return filepath.Join(cache, "launch", fmt.Sprintf("%x", sha256.Sum256([]byte(archive))))
}

func rememberLaunch(archive, root, entry string, args []string, files map[string]bundleFile) {
	archive, err := filepath.Abs(archive)
	if err != nil {
		return
	}
	cache, err := bundleCache(false)
	if err != nil {
		return
	}
	info, err := os.Stat(archive)
	if err != nil || cacheStamp(info) == (fileStamp{}) {
		return
	}
	names := map[string]bool{".": true}
	for name := range files {
		names[name] = true
		for d := path.Dir(name); !names[d]; d = path.Dir(d) {
			names[d] = true
		}
	}
	record := launchRecord{Archive: cacheStamp(info), Size: info.Size(), Root: root, Entry: entry, Args: args}
	for name := range names {
		record.Paths = append(record.Paths, name)
	}
	sort.Strings(record.Paths)
	for _, name := range record.Paths {
		st, err := os.Lstat(filepath.Join(root, filepath.FromSlash(name)))
		if err != nil {
			return
		}
		stamp := cacheStamp(st)
		if stamp == (fileStamp{}) {
			return
		}
		record.Stamps = append(record.Stamps, stamp)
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
	info, err := os.Stat(archive)
	if err != nil {
		return 0, false, nil
	}
	raw, err := os.ReadFile(launchRecordPath(cache, archive))
	if err != nil {
		return 0, false, nil
	}
	record, err := decodeLaunchRecord(raw)
	if err != nil || record.Archive == (fileStamp{}) || record.Archive != cacheStamp(info) ||
		record.Size != info.Size() || !record.unchanged() {
		return 0, false, nil
	}
	code, err := launchBundle(record.Root, record.Entry, append(append([]string{}, record.Args...), extra...))
	return code, true, err
}
