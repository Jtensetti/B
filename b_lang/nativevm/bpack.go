package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
)

const zipZstd = 93

type bundleFile struct {
	Path       string `json:"path"`
	SHA256     string `json:"sha256"`
	Size       int64  `json:"size"`
	Executable bool   `json:"executable"`
}

type bundleTarget struct {
	OS    string       `json:"os"`
	Arch  string       `json:"arch"`
	Entry string       `json:"entry"`
	Args  []string     `json:"args"`
	Files []bundleFile `json:"files"`
}

type bundleManifest struct {
	Format               string             `json:"format"`
	Version              int                `json:"version"`
	Edition              string             `json:"edition"`
	DeflateRestarts      map[string][]int64 `json:"deflate_restarts,omitempty"`
	ExternalRequirements []string           `json:"external_requirements"`
	Targets              []bundleTarget     `json:"targets"`
}

type bundle struct {
	timing    *hiveTiming
	inflaters chan []byte
	zip       *os.File
	stamp     fileStamp
	size      int64
	members   map[string]*zip.File
	manifest  bundleManifest
	key       string

	storedSplit int64 // largest stored member size to hash inline during staging
}

func validHash(h string) bool {
	b, err := hex.DecodeString(h)
	return err == nil && len(b) == sha256.Size && strings.ToLower(h) == h
}

func localBundlePath(s string) bool {
	if !fs.ValidPath(s) || s == "." || strings.ContainsAny(s, "\\:\x00") || !filepath.IsLocal(filepath.FromSlash(s)) {
		return false
	}
	for _, part := range strings.Split(s, "/") {
		if strings.HasSuffix(part, ".") || strings.HasSuffix(part, " ") {
			return false
		}
	}
	return true
}

func openBundle(filename string) (*bundle, error) {
	r, err := os.Open(filename)
	if err != nil {
		return nil, err
	}
	b, err := openBundleFile(r)
	if err != nil {
		r.Close()
	}
	return b, err
}

// The caller owns r on failure, or through the returned bundle on success.
func openBundleFile(r *os.File) (*bundle, error) {
	b := &bundle{zip: r, members: map[string]*zip.File{}, inflaters: make(chan []byte, min(runtime.GOMAXPROCS(0), 8))}
	for i := 0; i < cap(b.inflaters); i++ {
		b.inflaters <- nil
	}
	st, err := r.Stat()
	if err != nil {
		return nil, err
	}
	b.stamp = openedArchiveStamp(r, st)
	b.size = st.Size()
	reader, err := zip.NewReader(r, b.size)
	if err != nil {
		return nil, err
	}
	reader.RegisterDecompressor(zipZstd, make(zstdDecoders, cap(b.inflaters)).open)
	for _, f := range reader.File {
		if _, exists := b.members[f.Name]; exists {
			return nil, fmt.Errorf("duplicate archive member %q", f.Name)
		}
		if f.Name != "bpack.json" && !(strings.HasPrefix(f.Name, "blobs/") && validHash(strings.TrimPrefix(f.Name, "blobs/"))) {
			return nil, fmt.Errorf("unexpected archive member %q", f.Name)
		}
		if !f.Mode().IsRegular() || (f.Method != zip.Store && f.Method != zip.Deflate && f.Method != zipZstd) {
			return nil, fmt.Errorf("unsupported ZIP member %q", f.Name)
		}
		b.members[f.Name] = f
	}
	header := b.members["bpack.json"]
	if header == nil || header.UncompressedSize64 > 16<<20 {
		return nil, errors.New("missing or oversized bpack.json")
	}
	f, err := header.Open()
	if err != nil {
		return nil, err
	}
	defer f.Close()
	raw, err := io.ReadAll(io.LimitReader(f, (16<<20)+1))
	if err != nil || len(raw) > 16<<20 {
		return nil, errors.New("invalid bpack.json")
	}
	if err := json.Unmarshal(raw, &b.manifest); err != nil {
		return nil, err
	}
	if b.manifest.Format != "bpack" || b.manifest.Version != 1 || b.manifest.Edition == "" {
		return nil, errors.New("unsupported bpack format, version or missing source edition")
	}
	b.key = fmt.Sprintf("%x", sha256.Sum256(raw))
	return b, nil
}

// Drop both the distribution handle and its decoder buffers before a long-lived
// program starts. The program runs entirely from verified bytes or cached files.
func (b *bundle) release() error {
	if b.zip == nil {
		return nil
	}
	err := b.zip.Close()
	b.zip = nil
	b.members = nil
	b.inflaters = nil
	b.manifest = bundleManifest{}
	return err
}

func (b *bundle) selectTarget() (*bundleTarget, error) {
	var best *bundleTarget
	bestScore := -1
	for i := range b.manifest.Targets {
		t := &b.manifest.Targets[i]
		native := t.OS == runtime.GOOS && t.Arch == runtime.GOARCH
		portable := t.Entry == "@bir" && t.OS == "any" && t.Arch == "any"
		if !native && !portable {
			continue
		}
		score := 0
		if native {
			score = 1
		}
		if score == bestScore {
			return nil, errors.New("ambiguous bpack target")
		}
		if score > bestScore {
			best = t
			bestScore = score
		}
	}
	if best == nil {
		return nil, fmt.Errorf("no bpack target for %s/%s", runtime.GOOS, runtime.GOARCH)
	}
	return best, nil
}

func (b *bundle) validateFiles(t *bundleTarget) (map[string]bundleFile, error) {
	files := make(map[string]bundleFile, len(t.Files))
	names := map[string]bool{}
	for _, spec := range t.Files {
		name := spec.Path
		if t.OS == "windows" || t.OS == "darwin" {
			name = strings.ToLower(name)
		}
		if !localBundlePath(spec.Path) || names[name] || !validHash(spec.SHA256) || spec.Size < 0 {
			return nil, fmt.Errorf("invalid or duplicate file %q", spec.Path)
		}
		names[name] = true
		h := b.members["blobs/"+spec.SHA256]
		if h == nil || h.UncompressedSize64 != uint64(spec.Size) {
			return nil, fmt.Errorf("absent or wrong-sized blob for %s", spec.Path)
		}
		files[spec.Path] = spec
	}
	for name := range names {
		for d := path.Dir(name); d != "."; d = path.Dir(d) {
			if names[d] {
				return nil, fmt.Errorf("file used as directory: %s", d)
			}
		}
	}
	if t.Entry == "@bir" {
		if len(t.Args) != 1 {
			return nil, errors.New("@bir requires one archived BIR path")
		}
		if _, ok := files[t.Args[0]]; !ok {
			return nil, errors.New("missing archived BIR entry")
		}
	} else if !files[t.Entry].Executable {
		return nil, errors.New("entry must be a listed executable")
	}
	return files, nil
}

// One scratch buffer per active inflater. A Zstandard block can produce up
// to 128 KiB at once. Keep the buffers private to this archive.
func (b *bundle) takeBuffer() []byte {
	return b.takeBufferOfSize(128 << 10)
}

func (b *bundle) takeBufferOfSize(size int) []byte {
	buf := <-b.inflaters
	if cap(buf) < size {
		return make([]byte, size)
	}
	return buf[:size]
}

func (b *bundle) writeBlob(dest io.Writer, spec bundleFile) error {
	member := b.members["blobs/"+spec.SHA256]
	if file, ok := dest.(*os.File); ok {
		used := false
		var err error
		if len(b.manifest.DeflateRestarts[spec.SHA256]) > 0 {
			used, err = true, b.writeIndexed(file, spec)
		} else if nativeZstdAvailable && member.Method == zipZstd && spec.Size >= 128<<10 &&
			member.Flags & ^uint16(0x800) == 0 {
			// Only ordinary seekable, unencrypted members. The ZIP reader
			// remains responsible for entries with a trailing data descriptor.
			used, err = true, b.writeNativeZstd(file, spec, member)
		}
		if used && err == nil {
			return nil
		}
		if used {
			// Rewind only this unpublished staging file. The ordinary reader
			// verifies the complete original bytes under the existing rules.
			if err := file.Truncate(0); err != nil {
				return err
			}
			if _, err := file.Seek(0, 0); err != nil {
				return err
			}
		}
	}
	_, staging := dest.(*os.File)
	split := staging && member.Method == zip.Store && spec.Size >= 1<<20 &&
		spec.Size > b.storedSplit && runtime.GOMAXPROCS(0) > 1
	// Amortize channel handoffs for large stored files. The two alternating
	// buffers together use at most 1 MiB per active copy, independent of size.
	block := 128 << 10
	if split && spec.Size >= 16<<20 {
		block = 512 << 10
	}
	buf := b.takeBufferOfSize(block)
	defer func() { b.inflaters <- buf }()
	f, err := member.Open()
	if err != nil {
		return err
	}
	defer f.Close()
	var n int64
	var sum []byte
	if split {
		n, sum, err = streamStored(dest, f, buf)
	} else {
		hash := sha256.New()
		n, err = io.CopyBuffer(io.MultiWriter(dest, hash), f, buf)
		sum = hash.Sum(nil)
	}
	if err != nil {
		return err
	}
	if n != spec.Size || hex.EncodeToString(sum) != spec.SHA256 {
		return fmt.Errorf("checksum mismatch: %s", spec.Path)
	}
	return nil
}

// Object modes are part of the cache key because hard links share permissions.
func (s bundleFile) mode() os.FileMode {
	if runtime.GOOS == "windows" {
		return 0600 // Windows ACLs govern execution; allow ordinary cache removal.
	}
	if s.Executable {
		return 0555
	}
	return 0444
}

func makeDirectory(dir string) error {
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	st, err := os.Lstat(dir)
	if err != nil {
		return err
	}
	if !st.IsDir() {
		return fmt.Errorf("invalid cache directory %s", dir)
	}
	return nil
}

func fileDigestOK(file string, s bundleFile) (bool, error) {
	st, err := os.Lstat(file)
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !st.Mode().IsRegular() || st.Size() != s.Size {
		return false, nil
	}
	if runtime.GOOS != "windows" && st.Mode().Perm() != s.mode() {
		return false, nil
	}
	f, err := openVerifiedCacheFile(file)
	if err != nil {
		return false, err
	}
	defer f.Close()
	h := sha256.New()
	if _, err = io.Copy(h, f); err != nil {
		return false, err
	}
	return hex.EncodeToString(h.Sum(nil)) == s.SHA256, nil
}

func (b *bundle) writeNewFile(name string, s bundleFile) error {
	f, err := os.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_RDWR, s.mode())
	if err != nil {
		return err
	}
	writeErr := b.writeBlob(f, s)
	if writeErr == nil {
		writeErr = f.Chmod(s.mode())
	}
	closeErr := f.Close()
	if writeErr != nil {
		return writeErr
	}
	return closeErr
}

// first is already verified and closed, inside the unpublished private target.
// On a fresh hard-link-capable filesystem it can stay exactly where the client
// will read it. Competing stages must adopt the same winning object inode.
func publishStagedObject(first, object string, s bundleFile) (firstInPlace bool, err error) {
	if err := os.Link(first, object); err == nil {
		return true, nil
	}
	if ok, err := fileDigestOK(object, s); err != nil {
		return false, err
	} else if ok {
		return false, finishCacheOperation(func() error { return os.Remove(first) })
	}
	// Serialize repair when two targets both saw the same damaged inode.
	// Otherwise the second rename could unlink the already verified winner.
	// This path also supports filesystems without hard links.
	lock, err := lockBundleTarget(filepath.Join(filepath.Dir(filepath.Dir(object)), "object-repair"))
	if err != nil {
		return false, err
	}
	defer lock.Close()
	if ok, err := fileDigestOK(object, s); err != nil {
		return false, err
	} else if ok {
		return false, finishCacheOperation(func() error { return os.Remove(first) })
	}
	return false, finishCacheOperation(func() error { return os.Rename(first, object) })
}

// A fresh target often contains independent, compressed native libraries.
// Start the largest objects first and materialize aliases from one verified
// copy. No worker publishes a partial target.
func (b *bundle) prepare(stage, objects string, files []bundleFile) (validationRecord, error) {
	// Only these workers populate the new private stage. Create each parent
	// once, before workers start writing regular files and hard links into it.
	directories := map[string]bool{".": true}
	groups := map[string][]bundleFile{}
	for _, s := range files {
		dir := path.Dir(s.Path)
		if !directories[dir] {
			if err := makeDirectory(filepath.Join(stage, filepath.FromSlash(dir))); err != nil {
				return nil, err
			}
			directories[dir] = true
		}
		key := s.SHA256
		if s.Executable {
			key += ".x"
		}
		groups[key] = append(groups[key], s)
	}
	work := make([][]bundleFile, 0, len(groups))
	for _, set := range groups {
		work = append(work, set)
	}
	sort.Slice(work, func(i, j int) bool { return work[i][0].Size > work[j][0].Size })
	b.timing.mark("cache_plan")
	cpus := min(runtime.GOMAXPROCS(0), 8)
	workers := min(cpus, len(work))
	// A target may be staged concurrently for different consumers. Keep the
	// work estimate local, sharing immutable archive data and the buffer pool.
	stageBundle := *b
	stageBundle.storedSplit = independentShare(work, cpus)
	queue := make(chan []bundleFile, len(work))
	for _, set := range work {
		queue <- set
	}
	close(queue)
	results := make(chan error, workers)
	for i := 0; i < workers; i++ {
		go func() {
			for set := range queue {
				if err := stageBundle.placeFiles(stage, objects, set); err != nil {
					results <- err
					return
				}
			}
			results <- nil
		}()
	}
	var problem error
	for i := 0; i < workers; i++ {
		if err := <-results; err != nil && problem == nil {
			problem = err
		}
	}
	if problem != nil {
		return nil, problem
	}
	b.timing.mark("cache_payloads")
	// Only these platforms expose the change stamp through Lstat. Windows
	// obtains the launch record stamps by enumerating each directory below.
	if runtime.GOOS != "linux" && runtime.GOOS != "darwin" {
		return nil, nil
	}
	stamps := validationRecord{}
	for _, s := range files {
		if info, err := os.Lstat(filepath.Join(stage, filepath.FromSlash(s.Path))); err == nil {
			if stamp := cacheStamp(info); stamp != (fileStamp{}) {
				stamps[s.Path] = stamp
			}
		}
	}
	return stamps, nil
}

func (b *bundle) placeFiles(stage, objects string, set []bundleFile) error {
	first := set[0]
	obj := filepath.Join(objects, first.SHA256)
	if first.Executable {
		obj += ".x"
	}
	ok, err := fileDigestOK(obj, first)
	if err != nil {
		return err
	}
	if !ok {
		name := filepath.Join(stage, filepath.FromSlash(first.Path))
		if err := b.writeNewFile(name, first); err != nil {
			return err
		}
		inPlace, err := publishStagedObject(name, obj, first)
		if err != nil {
			return err
		}
		if inPlace {
			set = set[1:]
		}
	}
	for _, s := range set {
		target := filepath.Join(stage, filepath.FromSlash(s.Path))
		if err = os.Link(obj, target); err == nil {
			continue
		}
		// Filesystems without hard links can still run the package.
		if err := b.writeNewFile(target, s); err != nil {
			return err
		}
	}
	return nil
}

// bundleCache returns the user's private bpack cache, creating it when asked.
func bundleCache(create bool) (string, error) {
	cache := os.Getenv("BPACK_CACHE")
	if cache == "" {
		d, err := os.UserCacheDir()
		if err != nil {
			return "", err
		}
		cache = filepath.Join(d, "b", "bpack")
	}
	cache, err := filepath.Abs(cache)
	if err != nil {
		return "", err
	}
	if create {
		if err = makeDirectory(cache); err != nil {
			return "", err
		}
	}
	if info, err := os.Lstat(cache); err != nil {
		return "", err
	} else if !info.IsDir() {
		return "", fmt.Errorf("invalid cache directory %s", cache)
	} else if runtime.GOOS != "windows" && info.Mode().Perm()&0022 != 0 {
		return "", errors.New("bpack cache is writable by other users")
	}
	return cache, nil
}

func (b *bundle) materialize(t *bundleTarget, files map[string]bundleFile) (string, error) {
	tree, _, err := b.materializeWithStamps(t, files)
	return tree, err
}

// Only the process that publishes a new, verified tree gets its original
// stamps. A racing producer or an existing tree follows full validation.
func (b *bundle) materializeWithStamps(t *bundleTarget, files map[string]bundleFile) (string, validationRecord, error) {
	cache, err := bundleCache(true)
	if err != nil {
		return "", nil, err
	}
	objects := filepath.Join(cache, "objects")
	if err = makeDirectory(objects); err != nil {
		return "", nil, err
	}
	trees := filepath.Join(cache, "targets")
	if err = makeDirectory(trees); err != nil {
		return "", nil, err
	}
	tree := filepath.Join(trees, b.key+"-"+runtime.GOOS+"-"+runtime.GOARCH)
	if _, err = os.Lstat(tree); os.IsNotExist(err) {
		created, stamps, err := b.publishMissingTarget(tree, objects, t.Files)
		if err != nil {
			return "", nil, err
		}
		if created {
			return tree, stamps, nil
		}
	} else if err != nil {
		return "", nil, err
	}
	stamps, err := validateTree(tree, files)
	if err != nil {
		return "", nil, fmt.Errorf("%w; remove the cached target %s to restore it from this .bpack", err, tree)
	}
	return tree, stamps, nil
}

// Keep the lock inode in the private cache. Closing its handle, including on
// process termination, releases the OS lock without unlink/recreation races.
func lockBundleTarget(tree string) (*os.File, error) {
	file, err := os.OpenFile(tree+".lock", os.O_RDWR|os.O_CREATE, 0600)
	if err != nil {
		return nil, err
	}
	if err = lockTargetFile(file); err != nil {
		file.Close()
		return nil, &os.PathError{Op: "lock target", Path: file.Name(), Err: err}
	}
	return file, nil
}

func (b *bundle) publishMissingTarget(tree, objects string, files []bundleFile) (bool, validationRecord, error) {
	lock, err := lockBundleTarget(tree)
	if err != nil {
		return false, nil, err
	}
	defer lock.Close()
	// Another process may have published while we waited. The caller still
	// validates that tree. Only this process's freshly verified tree can skip it.
	if _, err := os.Lstat(tree); !os.IsNotExist(err) {
		return false, nil, err
	}
	stage, err := os.MkdirTemp(filepath.Dir(tree), ".stage-*")
	if err != nil {
		return false, nil, err
	}
	defer os.RemoveAll(stage)
	b.timing.mark("cache_stage")
	stamps, err := b.prepare(stage, objects, files)
	if err != nil {
		return false, nil, err
	}
	if err := finishCacheOperation(func() error { return os.Rename(stage, tree) }); err != nil {
		if _, statErr := os.Lstat(tree); statErr == nil {
			return false, nil, nil
		}
		return false, nil, err
	}
	rememberStamps(tree+".verified", stamps)
	b.timing.mark("cache_publish")
	return true, stamps, nil
}

// Validation records belong to the user's private cache. On filesystems that
// expose an inode change time, unchanged verified objects need not be reread.
// Creation, chmod, writes and resetting mtime all change this fingerprint.
type fileStamp [4]uint64
type validationRecord map[string]fileStamp

func rememberStamps(name string, stamps validationRecord) {
	if len(stamps) == 0 {
		return
	}
	f, err := os.CreateTemp(filepath.Dir(name), ".verified-*")
	if err != nil {
		return
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(stamps)
	closeErr := f.Close()
	if err == nil && closeErr == nil {
		os.Rename(f.Name(), name)
	}
}

func validateTree(root string, files map[string]bundleFile) (validationRecord, error) {
	recordFile := root + ".verified"
	record := validationRecord{}
	if raw, err := os.ReadFile(recordFile); err == nil {
		_ = json.Unmarshal(raw, &record)
	}
	if record == nil {
		record = validationRecord{}
	}
	changed := false
	// A new launch record can reuse only stamps seen on validated files,
	// never entries copied wholesale from the previous on-disk record.
	var verified validationRecord
	if runtime.GOOS == "linux" || runtime.GOOS == "darwin" {
		verified = make(validationRecord, len(files))
	}
	directories := map[string]bool{".": true}
	for name := range files {
		for d := path.Dir(name); !directories[d]; d = path.Dir(d) {
			directories[d] = true
		}
	}
	seen := 0
	err := filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(root, p)
		if err != nil {
			return err
		}
		rel = filepath.ToSlash(rel)
		if d.IsDir() {
			if !directories[rel] {
				return fmt.Errorf("unexpected cached directory %s", p)
			}
			return nil
		}
		s, ok := files[rel]
		if !ok {
			return fmt.Errorf("unexpected cached file %s", p)
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		stamp := cacheStamp(info)
		if stamp != (fileStamp{}) && record[s.Path] == stamp && info.Mode().IsRegular() && info.Size() == s.Size && (runtime.GOOS == "windows" || info.Mode().Perm() == s.mode()) {
			if verified != nil {
				verified[s.Path] = stamp
			}
			seen++
			return nil
		}
		ok, err = fileDigestOK(p, s)
		if err != nil {
			return err
		}
		if !ok {
			return fmt.Errorf("cached file failed verification: %s", p)
		}
		if stamp != (fileStamp{}) {
			record[s.Path] = stamp
			if verified != nil {
				verified[s.Path] = stamp
			}
			changed = true
		}
		seen++
		return nil
	})
	if err != nil {
		return nil, err
	}
	if seen != len(files) {
		// Avoid additional filesystem work on the normal verified launch.
		// Bound the report, but count all missing members in one diagnosis.
		const shown = 8
		names := make([]string, 0, len(files))
		for name := range files {
			names = append(names, name)
		}
		sort.Strings(names)
		missing := make([]string, 0, shown)
		count := 0
		for _, name := range names {
			if _, err := os.Lstat(filepath.Join(root, filepath.FromSlash(name))); os.IsNotExist(err) {
				count++
				if len(missing) < shown {
					missing = append(missing, strconv.Quote(name))
				}
			}
		}
		if count > shown {
			return nil, fmt.Errorf("cached target is incomplete: missing %s (first %d of %d)", strings.Join(missing, ", "), shown, count)
		}
		if count > 0 {
			return nil, fmt.Errorf("cached target is incomplete: missing %s", strings.Join(missing, ", "))
		}
		return nil, errors.New("cached target is incomplete")
	}
	if changed {
		rememberStamps(recordFile, record)
	}
	return verified, nil
}

func runBundle(filename string, extra []string) (int, error) {
	timing := startHiveTiming()
	b, err := openBundle(filename)
	if err != nil {
		return 1, err
	}
	return runOpenedBundle(b, extra, timing, nil)
}

func runOpenedBundle(b *bundle, extra []string, timing *hiveTiming, beforeHandoff func() error) (int, error) {
	defer b.release()
	b.timing = timing
	timing.mark("archive_open")
	t, err := b.selectTarget()
	if err != nil {
		return 1, err
	}
	files, err := b.validateFiles(t)
	if err != nil {
		return 1, err
	}
	timing.mark("manifest_check")
	if t.Entry == "@bir" {
		if len(extra) > 0 {
			return 1, errors.New("BIR program arguments are unsupported")
		}
		var buf bytes.Buffer
		if err = b.writeBlob(&buf, files[t.Args[0]]); err != nil {
			return 1, err
		}
		if err = b.release(); err != nil {
			return 1, err
		}
		if beforeHandoff != nil {
			if err := beforeHandoff(); err != nil {
				return 1, err
			}
		}
		execute(loadProgram(buf.Bytes()), os.Stdin, os.Stdout)
		return 0, nil
	}
	root, entry, args, err := b.prepareHostedLaunch(t, files)
	if err != nil {
		return 1, err
	}
	if err := b.release(); err != nil {
		return 1, err
	}
	if beforeHandoff != nil {
		if err := beforeHandoff(); err != nil {
			return 1, err
		}
	}
	timing.mark("launch_handoff")
	return launchBundle(root, entry, append(args, extra...), timing)
}

// Installation and a first launch publish the same verified command. Only
// runBundle appends caller arguments and starts the program.
func (b *bundle) prepareHostedLaunch(t *bundleTarget, files map[string]bundleFile) (root, entry string, args []string, err error) {
	root, stamps, err := b.materializeWithStamps(t, files)
	if err != nil {
		return "", "", nil, err
	}
	args = make([]string, 0, len(t.Args))
	for _, arg := range t.Args {
		if s, found := strings.CutPrefix(arg, "@file:"); found {
			if _, ok := files[s]; !ok {
				return "", "", nil, fmt.Errorf("missing argument file %s", s)
			}
			arg = filepath.Join(root, filepath.FromSlash(s))
		}
		args = append(args, arg)
	}
	entry = filepath.Join(root, filepath.FromSlash(t.Entry))
	b.rememberLaunchWithStamps(root, entry, args, files, stamps)
	b.timing.mark("launch_record")
	return root, entry, args, nil
}

func launchBundle(root, entry string, args []string, timing *hiveTiming) (int, error) {
	env := make([]string, 0, len(os.Environ())+3)
	for _, item := range os.Environ() {
		k, _, _ := strings.Cut(item, "=")
		k = strings.ToUpper(k)
		if strings.HasPrefix(k, "PYTHON") || strings.HasPrefix(k, "_PYI_") || strings.HasPrefix(k, "LD_") || strings.HasPrefix(k, "DYLD_") || k == "NODE_OPTIONS" || k == "NODE_PATH" || k == "NODE_COMPILE_CACHE" || k == "BPACK_ROOT" || k == "B_PROGRAM_DIR" || k == "BEE_HIVE_TIMING" {
			continue
		}
		env = append(env, item)
	}
	env = append(env, "BPACK_ROOT="+root, "PYTHONDONTWRITEBYTECODE=1", "PYTHONNOUSERSITE=1")
	return launchBundleEntry(entry, args, env, timing)
}
