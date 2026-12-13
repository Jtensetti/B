//go:build bee_toolchain_v2 && !bee_pure_runner

package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
)

// Preserve the original v1 map encoding, including alphabetic key order
// and its final newline. Both publication and recovery use this exact form.
type rebuildPlan struct {
	Arch          string `json:"arch"`
	Edition       string `json:"edition"`
	Format        string `json:"format"`
	OS            string `json:"os"`
	Product       string `json:"product"`
	ProductSHA256 string `json:"product_sha256"`
	Source        string `json:"source"`
	Tool          string `json:"tool"`
}

func (p rebuildPlan) encode() ([]byte, error) {
	data, err := json.Marshal(p)
	if err != nil {
		return nil, err
	}
	return append(data, '\n'), nil
}

// Freeze only the inputs consumed by this build. The portable entrypoint
// remains a Comb. The exact platform tool is passive data, never a launcher.
type frozenInputs struct {
	root      string
	files     map[string][]byte
	remaining int64
}

func (f *frozenInputs) relative(name string) string {
	path, err := filepath.Abs(name)
	if err != nil {
		fail("E_FREEZE: %v", err)
	}
	rel, err := filepath.Rel(f.root, path)
	if err != nil || !filepath.IsLocal(rel) {
		fail("E_FREEZE: input outside project: %s", name)
	}
	return filepath.ToSlash(rel)
}

func (f *frozenInputs) add(name string, body []byte) {
	if int64(len(body)) > f.remaining || len(f.files) >= maxExportTreeMembers {
		fail("E_FREEZE: project exceeds recovery bounds")
	}
	f.remaining -= int64(len(body))
	f.files[name] = body
}

func (f *frozenInputs) read(name string) []byte {
	rel := f.relative(name)
	member := "rebuild/src/" + rel
	if data, ok := f.files[member]; ok {
		return data
	}
	if sourcePath(name) || combPath(name) {
		refuseForeignLock(name)
	}
	input, size := f.open(rel, f.remaining)
	defer input.Close()
	data, err := io.ReadAll(io.LimitReader(input, size+1))
	if err != nil || int64(len(data)) != size {
		fail("E_FREEZE: input changed while reading %s", rel)
	}
	f.add(member, data)
	return data
}

func (f *frozenInputs) open(rel string, limit int64) (*os.File, int64) {
	// Files can reside under a symlinked workspace root. Never follow
	// symlinks inside a project when collecting distributable sources.
	path := f.root
	var before os.FileInfo
	for _, part := range strings.Split(rel, "/") {
		path = filepath.Join(path, part)
		info, err := os.Lstat(path)
		if err != nil || info.Mode()&os.ModeSymlink != 0 {
			fail("E_FREEZE: missing or linked input: %s", rel)
		}
		before = info
	}
	if before == nil || !before.Mode().IsRegular() || before.Size() > limit {
		fail("E_FREEZE: expected a bounded regular file: %s", rel)
	}
	input, err := os.Open(path)
	if err != nil {
		fail("E_FREEZE: %v", err)
	}

	now, err := input.Stat()
	if err != nil || !os.SameFile(before, now) {
		input.Close()
		fail("E_FREEZE: file changed during open: %s", rel)
	}
	return input, before.Size()
}

func (c beeCompiler) freeze(exe *os.File, args []string) int {
	if len(args) != 3 || !sourcePath(args[0]) || args[1] != "-o" || !strings.EqualFold(filepath.Ext(args[2]), ".hive") {
		fail("E_USAGE: %s", beeUsage)
	}
	source, output := args[0], args[2]
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		fail("E_OUTPUT: freeze requires a new output")
	}
	manifest, root := projectLocation(source)
	f := frozenInputs{root: root, files: map[string][]byte{}, remaining: maxExportTreeBytes}
	if manifest == "" {
		// Prevent ambient manifests on the destination machine from changing
		// the edition, libraries or examples of a previously unmarked source.
		f.add("rebuild/src/b.toml", []byte("[language]\nedition = \""+beeCompilerEdition+"\"\n"))
	}
	c.capture = f.read
	publish := func(comb []byte) error {
		f.add("rebuild/program.comb", comb)
		st, err := exe.Stat()
		if err != nil {
			return err
		}
		if st.Size() > f.remaining {
			return fmt.Errorf("tool exceeds recovery budget")
		}
		tool, err := io.ReadAll(io.NewSectionReader(exe, 0, st.Size()))
		if err != nil || int64(len(tool)) != st.Size() {
			return fmt.Errorf("could not read exact compiler")
		}
		binary := "bin/bee"
		if runtime.GOOS == "windows" {
			binary += ".exe"
		}
		f.add("rebuild/"+binary, tool)
		plan := rebuildPlan{
			Arch: runtime.GOARCH, Edition: beeCompilerEdition, Format: "bee-rebuild-v1", OS: runtime.GOOS,
			Product: "program.comb", ProductSHA256: fmt.Sprintf("%x", sha256.Sum256(comb)),
			Source: "src/" + f.relative(source), Tool: binary,
		}
		data, err := plan.encode()
		if err != nil {
			return err
		}
		f.add("rebuild/plan.json", data)
		if path, dir := projectLocation(source); path != manifest || dir != root {
			return fmt.Errorf("project manifest changed during build")
		}
		return f.publish(output, manifest == "")
	}
	frontend := sourceFrontend{defaultEdition: beeCompilerEdition, compile: c.compile, inputs: c.inputs, read: f.read, freeze: publish}
	return buildProject(exe, "build", []string{source, "--target", "comb"}, frontend)
}

func (f *frozenInputs) publish(output string, implicit bool) error {
	paths := sortedModuleNames(f.files)
	if err := validateRecoveryZIPNames(paths, true); err != nil {
		return err
	}
	// Revalidate captured files before publication. This detects a source
	// edit between reads, including same-sized replacements, without archiving
	// any files from a second traversal.
	for _, name := range paths {
		if rel, ok := strings.CutPrefix(name, "rebuild/src/"); ok {
			path := filepath.Join(f.root, filepath.FromSlash(rel))
			if implicit && rel == "b.toml" {
				if _, err := os.Lstat(path); !os.IsNotExist(err) {
					return fmt.Errorf("manifest appeared during build")
				}
				continue
			}
			if sourcePath(path) || combPath(path) {
				refuseForeignLock(path)
			}
			input, _ := f.open(rel, int64(len(f.files[name])))
			sum := sha256.New()
			n, err := io.Copy(sum, io.LimitReader(input, int64(len(f.files[name]))+1))
			input.Close()
			want := sha256.Sum256(f.files[name])
			if err != nil || n != int64(len(f.files[name])) || !bytes.Equal(sum.Sum(nil), want[:]) {
				return fmt.Errorf("input changed during build: %s", rel)
			}
		}
	}
	out, err := os.CreateTemp(filepath.Dir(output), ".bee-freeze-*")
	if err != nil {
		return err
	}
	defer os.Remove(out.Name())
	defer out.Close()
	destination := bundleTarget{OS: "any", Arch: "any", Entry: "@bir", Args: []string{"rebuild/program.comb"}}
	archive := zip.NewWriter(out)
	seen := map[string]bool{}
	for _, name := range paths {
		data := f.files[name]
		digest := fmt.Sprintf("%x", sha256.Sum256(data))
		destination.Files = append(destination.Files, bundleFile{Path: name, SHA256: digest, Size: int64(len(data))})
		if seen[digest] {
			continue
		}
		seen[digest] = true
		member, err := archive.Create("blobs/" + digest)
		if err != nil {
			return err
		}
		if _, err = member.Write(data); err != nil {
			return err
		}
	}
	header, err := archive.Create("bpack.json")
	if err != nil {
		return err
	}
	if err = json.NewEncoder(header).Encode(bundleManifest{Format: "bpack", Version: 1, Edition: beeCompilerEdition, Targets: []bundleTarget{destination}, ExternalRequirements: []string{}}); err != nil {
		return err
	}
	if err = archive.Close(); err != nil {
		return err
	}
	if _, _, err = inspectOpenedHive(out, true, false); err != nil {
		return err
	}
	if err = out.Close(); err != nil {
		return err
	}
	return os.Link(out.Name(), output)
}

// Validate the exact pinned file already opened by checkedFileExport.
// A rebuild tree is passive data. Generic exports may preserve executable
// permissions, so reject any such flags before exporting these members.
func checkRebuild(archive *bundle, target *bundleTarget, files map[string]bundleFile) error {
	invalid := fmt.Errorf("invalid Bee rebuild plan or payload")
	if len(archive.manifest.Targets) != 1 || archive.manifest.Edition != beeCompilerEdition ||
		len(archive.manifest.ExternalRequirements) != 0 || target.Entry != "@bir" ||
		len(target.Args) != 1 || target.Args[0] != "rebuild/program.comb" {
		return invalid
	}
	planFile, ok := files["rebuild/plan.json"]
	if !ok || planFile.Size > 64<<10 {
		return invalid
	}
	var data bytes.Buffer
	if err := archive.writeBlob(&data, planFile); err != nil {
		return err
	}
	var plan rebuildPlan
	if json.Unmarshal(data.Bytes(), &plan) != nil {
		return invalid
	}
	// The Go decoder alone accepts duplicate and case-insensitive keys.
	// Consumers must agree on every field, especially the source path.
	canonical, err := plan.encode()
	if err != nil || !bytes.Equal(data.Bytes(), canonical) ||
		plan.Format != "bee-rebuild-v1" || plan.Edition != beeCompilerEdition ||
		!exactSnapshotPlatform(plan.OS, plan.Arch) || !strings.HasPrefix(plan.Source, "src/") || !sourcePath(plan.Source) ||
		plan.Product != "program.comb" || files[target.Args[0]].SHA256 != plan.ProductSHA256 {
		return invalid
	}
	tool := "bin/bee"
	if plan.OS == "windows" {
		tool += ".exe"
	}
	if plan.Tool != tool {
		return invalid
	}
	for _, path := range []string{"rebuild/" + tool, "rebuild/" + plan.Source, "rebuild/src/b.toml"} {
		if _, ok := files[path]; !ok {
			return invalid
		}
	}
	for path, spec := range files {
		if spec.Executable || !(strings.HasPrefix(path, "rebuild/src/") || path == target.Args[0] || path == "rebuild/plan.json" || path == "rebuild/"+tool) {
			return invalid
		}
	}
	return nil
}
