package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"time"
	"unicode/utf8"
)

const maxReplacementCasesFile = 1 << 20

type replacementCase struct {
	Input  *string `json:"stdin"`
	Output *string `json:"stdout"`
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
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&cases); err != nil || decoder.Decode(new(any)) != io.EOF ||
		len(cases) == 0 || len(cases) > 8 {
		return nil, errors.New("expected 1–8 whole-program cases with stdin and stdout text")
	}
	for _, c := range cases {
		if c.Input == nil || c.Output == nil {
			return nil, errors.New("whole-program cases require stdin and stdout text")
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

func compareReplacementCases(baseline, baselineSHA, candidate, candidateSHA string, cases []replacementCase) error {
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	for i, c := range cases {
		for _, job := range []struct{ label, path, digest string }{
			{"baseline", baseline, baselineSHA}, {"replacement", candidate, candidateSHA},
		} {
			out := &expectedOutput{remaining: *c.Output}
			cmd := exec.CommandContext(ctx, executable, "run", "--expect-sha256", job.digest, job.path)
			cmd.WaitDelay = time.Second
			cmd.Stdin = strings.NewReader(*c.Input)
			cmd.Stdout = out
			cmd.Stderr = io.Discard
			err = cmd.Run()
			if ctx.Err() != nil {
				return fmt.Errorf("whole-program case %d: %s exceeded the time limit", i+1, job.label)
			}
			if out.different || err == nil && out.remaining != "" {
				return fmt.Errorf("whole-program case %d: %s stdout differs from the approved result", i+1, job.label)
			}
			if err != nil {
				return fmt.Errorf("whole-program case %d: %s did not run successfully", i+1, job.label)
			}
		}
	}
	return nil
}
