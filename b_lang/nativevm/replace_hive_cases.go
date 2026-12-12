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
	"unicode/utf8"
)

const maxReplacementCasesFile = 1 << 20

type replacementCase struct {
	Input, Output, Stderr *string
}

// A signed-off check must have a single interpretation. The default Go
// struct decoder silently accepts duplicate and case-insensitive keys.
func (c *replacementCase) UnmarshalJSON(data []byte) error {
	dec := json.NewDecoder(bytes.NewReader(data))
	if start, err := dec.Token(); err != nil || start != json.Delim('{') {
		return errors.New("expected a case object")
	}
	for dec.More() {
		key, err := dec.Token()
		if err != nil {
			return err
		}
		var text *string
		if err := dec.Decode(&text); err != nil || text == nil {
			return errors.New("expected text in case field")
		}
		switch {
		case key == "stdin" && c.Input == nil:
			c.Input = text
		case key == "stdout" && c.Output == nil:
			c.Output = text
		case key == "stderr" && c.Stderr == nil:
			c.Stderr = text
		default:
			return errors.New("unknown or duplicate case field")
		}
	}
	return nil
}

// An archive, receipt or launcher failure must never satisfy an error case.
func approvedRuntimeError(diagnostic string) bool {
	code, message, found := strings.Cut(diagnostic, ": ")
	if !found || len(message) < 2 || !strings.HasSuffix(message, "\n") ||
		strings.ContainsAny(message[:len(message)-1], "\r\n") {
		return false
	}
	switch code {
	case "E_ASSERT", "E_CONTRACT", "E_DIV_ZERO", "E_TYPE", "E_VALUE":
		return true
	}
	return false
}

func readReplacementCases(name, digest string) ([]replacementCase, error) {
	info, err := os.Stat(name)
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxReplacementCasesFile {
		return nil, errors.New("expected a regular whole-program cases file of at most 1 MiB")
	}
	file, err := os.Open(name)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err = file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > maxReplacementCasesFile {
		return nil, errors.New("expected a regular whole-program cases file of at most 1 MiB")
	}
	data, err := io.ReadAll(io.LimitReader(file, maxReplacementCasesFile+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxReplacementCasesFile || fmt.Sprintf("%x", sha256.Sum256(data)) != digest {
		return nil, errors.New("whole-program cases SHA-256 mismatch or size limit exceeded")
	}
	if !utf8.Valid(data) || !jsonScalarEscapes(string(data)) {
		return nil, errors.New("whole-program cases require Unicode scalar text")
	}
	var cases []replacementCase
	decoder := json.NewDecoder(bytes.NewReader(data))
	if err := decoder.Decode(&cases); err != nil || decoder.Decode(new(any)) != io.EOF ||
		len(cases) == 0 || len(cases) > 8 {
		return nil, errors.New("1–8 whole-program cases require stdin and stdout text and optional stderr")
	}
	for _, c := range cases {
		if c.Input == nil || c.Output == nil {
			return nil, errors.New("whole-program cases require stdin and stdout text")
		}
		if c.Stderr != nil && !approvedRuntimeError(*c.Stderr) {
			return nil, errors.New("stderr must be one complete Bee runtime diagnostic")
		}
	}
	return cases, nil
}

// Compare the stream as written rather than buffering or printing it.
type expectedOutput struct {
	remaining string
	different bool
}

func (w *expectedOutput) Write(b []byte) (int, error) {
	if !strings.HasPrefix(w.remaining, string(b)) {
		w.different = true
		return 0, errors.New("different output")
	}
	w.remaining = w.remaining[len(b):]
	return len(b), nil
}
