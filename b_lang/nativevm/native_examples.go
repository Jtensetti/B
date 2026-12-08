//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

type nativeExample struct {
	line int
	name string
	raw  []byte
	text bool
}

func (p *sourceParser) nativeExampleNumber(signed bool) string {
	sign := ""
	if signed && p.accept("-") {
		sign = "-"
	}
	if !decimalLiteral.MatchString(p.peek()) {
		p.problem("expected a numeric literal")
	}
	return sign + p.pop()
}

func readNativeExamples(path string) []byte {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		fail("E_LIBRARY_EXAMPLE: expected a regular file: %s", path)
	}
	file, err := os.Open(path)
	if err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxNativeExamplesBytes+1))
	if err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	if len(data) > maxNativeExamplesBytes {
		fail("E_LIBRARY_EXAMPLE: examples exceed 16 KiB")
	}
	return data
}

func (p *sourceParser) nativeExampleArgument() string {
	if strings.HasPrefix(p.peek(), "\"") {
		raw := p.pop()
		var value string
		if err := json.Unmarshal([]byte(raw), &value); err != nil {
			p.problem("invalid Text literal")
		}
		return raw
	}
	return p.nativeExampleNumber(true)
}

func (p *sourceParser) nativeExampleByteList() string {
	p.need("[")
	if p.accept("]") {
		return "[]"
	}
	var octets []string
	for {
		if len(octets) >= 4096 {
			p.problem("native byte example exceeds 4096 octets")
		}
		value, err := strconv.ParseUint(p.peek(), 10, 8)
		if err != nil {
			p.problem("expected an integer from 0 to 255 in native byte example")
		}
		p.pop()
		octets = append(octets, strconv.FormatUint(value, 10))
		if p.accept("]") {
			return "[" + strings.Join(octets, ", ") + "]"
		}
		p.need(",")
	}
}

// An explicit test file can only call a declared provider with numeric, Text
// or bounded byte-list literals. It cannot contain arbitrary Bee code.
func nativeExamplePrograms(path string, data []byte, providers map[string]*program) []nativeExample {
	p := sourceParser{tokens: lex(string(data), path, "0.38"), file: path, edition: "0.38"}
	var examples []nativeExample
	p.nl()
	for p.peek() != "<eof>" {
		line := p.tokens[p.pos].line
		if len(examples) >= 32 {
			p.problem("at most 32 native examples are supported")
		}
		p.need("example")
		alias := p.id()
		p.need(".")
		member := p.id()
		name := qualifiedName(alias, member)
		var fn *stmt
		if provider := providers[alias]; provider != nil {
			for i := range provider.Statements {
				if provider.Statements[i].Name == member {
					fn = &provider.Statements[i]
					break
				}
			}
		}
		if fn == nil {
			p.problem("unknown native function %s", name)
		}
		p.need("(")
		var args, labels []string
		var locals strings.Builder
		if !p.accept(")") {
			for {
				i := len(args)
				if i < len(fn.Parameters) && fn.Parameters[i].Type == "List[Int]" {
					literal := p.nativeExampleByteList()
					local := fmt.Sprintf("bee_octets_%d", i)
					// Give even an empty literal the declared byte-list type.
					fmt.Fprintf(&locals, "let %s: List[Int] = %s\n", local, literal)
					args = append(args, local)
					labels = append(labels, literal)
				} else {
					literal := p.nativeExampleArgument()
					args = append(args, literal)
					labels = append(labels, literal)
				}
				if p.accept(")") {
					break
				}
				p.need(",")
			}
		}
		p.need("==")
		var expected string
		printed := "bee_observed"
		text := fn.Type == "Text"
		if text {
			if !strings.HasPrefix(p.peek(), "\"") {
				p.problem("expected a Text literal")
			}
			expected = p.nativeExampleArgument()
			// A Text result can contain newlines or private values.
			// Keep the assertion, but write only a fixed success marker.
			printed = "1"
		} else {
			expected = p.nativeExampleNumber(true)
		}
		compare := "bee_observed == bee_expected"
		if p.accept("within") {
			if text {
				p.problem("Text examples require exact equality")
			}
			tolerance := p.nativeExampleNumber(false)
			compare = "magnitude(bee_observed - bee_expected) <= " + tolerance
		}
		if p.peek() != "<eof>" {
			p.need("\n")
			p.nl()
		}
		label := fmt.Sprintf("%s(%s) == %s", name, strings.Join(labels, ", "), expected)
		src := locals.String() + fmt.Sprintf("let bee_expected: %s = %s\nlet bee_observed = %s(%s)\nprint %s\nassert %s\n",
			fn.Type, expected, name, strings.Join(args, ", "), printed, compare)
		checked, links := compileSource(path, src, "0.38", providers)
		attach(checked, providers, links)
		raw, err := json.Marshal(checked)
		if err != nil {
			fail("E_LIBRARY_EXAMPLE: %v", err)
		}
		examples = append(examples, nativeExample{line: line, name: label, raw: raw, text: text})
	}
	if len(examples) == 0 {
		fail("E_LIBRARY_EXAMPLE: %s contains no native examples", path)
	}
	return examples
}

type exampleOutput struct {
	buffer   bytes.Buffer
	overflow bool
}

func (b *exampleOutput) Write(p []byte) (int, error) {
	if len(p) > 4096-b.buffer.Len() {
		b.overflow = true
		return len(p), nil
	}
	return b.buffer.Write(p)
}

func verifyNativeExamples(exe *os.File, path string, data []byte, providers map[string]*program, files map[string][]byte, jobs int) {
	cases := nativeExamplePrograms(path, data, providers)
	assets := make(map[string][]byte)
	for name, data := range files {
		if strings.HasPrefix(name, "native-assets/") {
			assets[name] = data
		}
	}
	if len(assets) != 0 && jobs != 1 {
		fail("E_LIBRARY_EXAMPLE: examples with native assets require --native-example-jobs 1")
	}
	hashes, descriptors := exampleSealedFiles(files)
	defer func() {
		for _, f := range descriptors {
			f.Close()
		}
	}()
	stage, err := os.MkdirTemp("", "bee-native-examples-")
	if err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	defer os.RemoveAll(stage)
	app := filepath.Join(stage, "check-example")
	if len(descriptors) == 0 {
		stageExampleFiles(exe, stage, app, files)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	for first := 0; first < len(cases); first += jobs {
		if ctx.Err() != nil {
			fail("E_LIBRARY_EXAMPLE: exceeded the replay time limit")
		}
		batch := cases[first:min(first+jobs, len(cases))]
		if len(batch) == 1 {
			if err := replayNativeExample(ctx, path, batch[0], stage, app, hashes, descriptors, assets); err != nil {
				fail("%s", err)
			}
			continue
		}
		results := make([]error, len(batch))
		var group sync.WaitGroup
		for i, example := range batch {
			group.Add(1)
			go func() {
				defer group.Done()
				results[i] = replayNativeExample(ctx, path, example, stage, app, hashes, descriptors, nil)
			}()
		}
		group.Wait()
		// In parallel mode report the first failing example in source order.
		for _, err := range results {
			if err != nil {
				fail("%s", err)
			}
		}
	}
}

func replayNativeExample(ctx context.Context, path string, example nativeExample, stage, app string, hashes []string, descriptors []*os.File, assets map[string][]byte) error {
	trial, done := context.WithTimeout(ctx, 5*time.Second)
	defer done()
	var cmd *exec.Cmd
	if len(descriptors) != 0 {
		cmd = exec.CommandContext(trial, "/proc/self/exe", append([]string{nativeExampleCommand}, hashes...)...)
		cmd.Stdin = bytes.NewReader(example.raw)
		cmd.ExtraFiles = descriptors
	} else {
		entry := filepath.Join(stage, fmt.Sprintf("example-%d.comb", example.line))
		if err := os.WriteFile(entry, example.raw, 0600); err != nil {
			return fmt.Errorf("E_LIBRARY_EXAMPLE: %v", err)
		}
		cmd = exec.CommandContext(trial, app, "run", entry)
	}
	cmd.Dir = stage
	cmd.Env = make([]string, 0, len(os.Environ())+1)
	for _, item := range os.Environ() {
		key, _, _ := strings.Cut(item, "=")
		if !strings.EqualFold(key, "BPACK_ROOT") {
			cmd.Env = append(cmd.Env, item)
		}
	}
	var assetRoot string
	if len(assets) != 0 {
		var err error
		assetRoot, err = os.MkdirTemp(stage, "assets-")
		if err != nil {
			return fmt.Errorf("E_LIBRARY_EXAMPLE: %w", err)
		}
		defer os.RemoveAll(assetRoot)
		if err := writeExampleAssets(assetRoot, assets); err != nil {
			return fmt.Errorf("E_LIBRARY_EXAMPLE: could not stage native assets: %w", err)
		}
		cmd.Env = append(cmd.Env, "BPACK_ROOT="+assetRoot)
	}
	cmd.WaitDelay = time.Second
	var stdout, stderr exampleOutput
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	err := cmd.Run()
	where := fmt.Sprintf("%s:%d: %s", path, example.line, example.name)
	if trial.Err() != nil {
		return fmt.Errorf("E_LIBRARY_EXAMPLE: %s timed out", where)
	}
	if assetRoot != "" {
		if changed := changedExampleAssets(assetRoot, assets); changed != nil {
			return fmt.Errorf("E_LIBRARY_EXAMPLE: %s changed staged native assets: %w", where, changed)
		}
	}
	if stdout.overflow || stderr.overflow {
		return fmt.Errorf("E_LIBRARY_EXAMPLE: %s exceeded the output limit", where)
	}
	if err != nil {
		if strings.Contains(stderr.buffer.String(), "E_ASSERT: B assertion failed") {
			if example.text {
				return fmt.Errorf("E_LIBRARY_BEHAVIOR: %s no longer holds; Text result differs", where)
			}
			return fmt.Errorf("E_LIBRARY_BEHAVIOR: %s no longer holds; library returned %q", where, strings.TrimSpace(stdout.buffer.String()))
		}
		return fmt.Errorf("E_LIBRARY_EXAMPLE: %s failed: %v (%q)", where, err, strings.TrimSpace(stderr.buffer.String()))
	}
	got := strings.TrimSpace(stdout.buffer.String())
	if got == "" || strings.ContainsAny(got, "\r\n") || stderr.buffer.Len() != 0 {
		return fmt.Errorf("E_LIBRARY_EXAMPLE: %s produced unexpected output", where)
	}
	return nil
}

func writeExampleAssets(root string, assets map[string][]byte) error {
	for _, name := range sortedModuleNames(assets) {
		dest := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(dest), 0700); err != nil {
			return err
		}
		if err := os.WriteFile(dest, assets[name], 0400); err != nil {
			return err
		}
	}
	return nil
}

// These checks detect persistent changes to the private replay data. The
// native provider still runs with the owner's permissions; this is not isolation.
func changedExampleAssets(root string, assets map[string][]byte) error {
	fd, err := syscall.Open(root, syscall.O_RDONLY|syscall.O_CLOEXEC|syscall.O_DIRECTORY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return err
	}
	anchor := os.NewFile(uintptr(fd), root)
	defer anchor.Close()
	dirs := map[string]bool{".": true}
	for name := range assets {
		for dir := filepath.Dir(name); dir != "."; dir = filepath.Dir(dir) {
			dirs[dir] = true
		}
	}
	seen := 0
	err = filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		name, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		if entry.IsDir() && dirs[name] {
			return nil
		}
		want, ok := assets[name]
		if !ok || !entry.Type().IsRegular() {
			return fmt.Errorf("unexpected entry %s", name)
		}
		file, err := openNativeAsset(anchor, name)
		if err != nil {
			return err
		}
		defer file.Close()
		info, err := file.Stat()
		if err != nil || !info.Mode().IsRegular() || info.Size() != int64(len(want)) {
			return fmt.Errorf("changed file %s", name)
		}
		h := sha256.New()
		n, err := io.Copy(h, io.LimitReader(file, int64(len(want))+1))
		digest := sha256.Sum256(want)
		if err != nil || n != int64(len(want)) || !bytes.Equal(h.Sum(nil), digest[:]) {
			return fmt.Errorf("changed file %s", name)
		}
		seen++
		return nil
	})
	if err == nil && seen != len(assets) {
		return fmt.Errorf("missing asset file")
	}
	return err
}

func stageExampleFiles(exe *os.File, stage, app string, files map[string][]byte) {
	// Keep one private copy of each already captured native blob. The normal
	// direct loader still verifies its digest in every fresh example process.
	if err := os.Mkdir(filepath.Join(stage, "native-libraries"), 0700); err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	for name, data := range files {
		if strings.HasPrefix(name, "native-libraries/") {
			if err := os.WriteFile(filepath.Join(stage, name), data, 0400); err != nil {
				fail("E_LIBRARY_EXAMPLE: %v", err)
			}
		}
	}
	engine, err := os.OpenFile(app, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0700)
	if err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	size, err := exe.Stat()
	if err != nil {
		engine.Close()
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	_, err = io.Copy(engine, io.NewSectionReader(exe, 0, size.Size()))
	closeErr := engine.Close()
	if err != nil || closeErr != nil {
		fail("E_LIBRARY_EXAMPLE: could not stage the runner: %v %v", err, closeErr)
	}
}
