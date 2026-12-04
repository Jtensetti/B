//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

type nativeExample struct {
	line int
	name string
	raw  []byte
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

const maxNativeExamplesBytes = 16 << 10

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

// An explicit test file can only call a declared provider with numeric
// literals. It is not the application and cannot contain arbitrary Bee code.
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
		var args []string
		if !p.accept(")") {
			for {
				args = append(args, p.nativeExampleNumber(true))
				if p.accept(")") {
					break
				}
				p.need(",")
			}
		}
		p.need("==")
		expected := p.nativeExampleNumber(true)
		compare := "bee_observed == bee_expected"
		if p.accept("within") {
			tolerance := p.nativeExampleNumber(false)
			compare = "magnitude(bee_observed - bee_expected) <= " + tolerance
		}
		if p.peek() != "<eof>" {
			p.need("\n")
			p.nl()
		}
		label := fmt.Sprintf("%s(%s) == %s", name, strings.Join(args, ", "), expected)
		src := fmt.Sprintf("let bee_expected: %s = %s\nlet bee_observed = %s(%s)\nprint bee_observed\nassert %s\n",
			fn.Type, expected, name, strings.Join(args, ", "), compare)
		checked, links := compileSource(path, src, "0.38", providers)
		attach(checked, providers, links)
		raw, err := json.Marshal(checked)
		if err != nil {
			fail("E_LIBRARY_EXAMPLE: %v", err)
		}
		examples = append(examples, nativeExample{line, label, raw})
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

func verifyNativeExamples(exe *os.File, path string, data []byte, providers map[string]*program, files map[string][]byte) {
	cases := nativeExamplePrograms(path, data, providers)
	stage, err := os.MkdirTemp("", "bee-native-examples-")
	if err != nil {
		fail("E_LIBRARY_EXAMPLE: %v", err)
	}
	defer os.RemoveAll(stage)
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
	app := filepath.Join(stage, "check-example")
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	for _, example := range cases {
		if ctx.Err() != nil {
			fail("E_LIBRARY_EXAMPLE: exceeded the replay time limit")
		}
		if err := pack(exe, example.raw, app); err != nil {
			fail("E_LIBRARY_EXAMPLE: %v", err)
		}
		trial, done := context.WithTimeout(ctx, 5*time.Second)
		cmd := exec.CommandContext(trial, app)
		cmd.Dir = stage
		cmd.WaitDelay = time.Second
		var stdout, stderr exampleOutput
		cmd.Stdout, cmd.Stderr = &stdout, &stderr
		err := cmd.Run()
		timedOut := trial.Err() != nil
		done()
		where := fmt.Sprintf("%s:%d: %s", path, example.line, example.name)
		if timedOut {
			fail("E_LIBRARY_EXAMPLE: %s timed out", where)
		}
		if stdout.overflow || stderr.overflow {
			fail("E_LIBRARY_EXAMPLE: %s exceeded the output limit", where)
		}
		if err != nil {
			if strings.Contains(stderr.buffer.String(), "E_ASSERT: B assertion failed") {
				fail("E_LIBRARY_BEHAVIOR: %s no longer holds; library returned %q", where, strings.TrimSpace(stdout.buffer.String()))
			}
			fail("E_LIBRARY_EXAMPLE: %s failed: %v (%q)", where, err, strings.TrimSpace(stderr.buffer.String()))
		}
		got := strings.TrimSpace(stdout.buffer.String())
		if got == "" || strings.ContainsAny(got, "\r\n") || stderr.buffer.Len() != 0 {
			fail("E_LIBRARY_EXAMPLE: %s produced unexpected output", where)
		}
	}
}
