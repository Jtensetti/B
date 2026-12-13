package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

const checkHiveStdioUsage = "bvm check-hive-stdio OLD_SHA=OLD NEW_SHA=NEW CASES_SHA=CASES.json [--publish NEW [--for-renewal]]"

type hiveStdioInput struct {
	label      string
	source     string
	digest     string
	private    *os.File
	standalone bool
	cleanEnv   bool
}

// An owner's validation step, not a sandbox: execute only both trusted,
// receipt-pinned Hive artifacts. Compare exactly and disclose no case output.
func checkHiveStdio(args []string, engine *os.File, result io.Writer) error {
	renewable := len(args) == 6 && args[5] == "--for-renewal"
	if renewable {
		args = args[:5]
	}
	output := ""
	if len(args) == 5 && args[3] == "--publish" && args[4] != "" {
		output, args = args[4], args[:3]
		if err := requireNewHiveOutput(output); err != nil {
			return err
		}
	}
	if len(args) != 3 {
		return errors.New(checkHiveStdioUsage)
	}
	digest := make([]string, len(args))
	names := make([]string, len(args))
	for i, arg := range args {
		hash, path, ok := strings.Cut(arg, "=")
		hash = strings.ToLower(hash)
		if !ok || !validHash(hash) || path == "" {
			return errors.New(checkHiveStdioUsage)
		}
		digest[i], names[i] = hash, path
	}
	cases, err := readReplacementCases(names[2], digest[2])
	if err != nil {
		return err
	}
	jobs := []hiveStdioInput{
		{label: "baseline", source: names[0], digest: digest[0]},
		{label: "candidate", source: names[1], digest: digest[1]},
	}
	// Authenticate the cases and both artifacts before either program starts.
	for i := range jobs {
		job := &jobs[i]
		job.cleanEnv = output != ""
		file, err := stagePinnedHive(job.source, job.digest)
		if err != nil {
			return fmt.Errorf("%s: %w", job.label, err)
		}
		defer os.Remove(file.Name())
		defer file.Close()
		if err := job.prepare(file); err != nil {
			return fmt.Errorf("%s: %w", job.label, err)
		}
	}
	if output != "" {
		return publishHiveRelease(jobs, cases, digest[2], output, engine, renewable, result)
	}
	if err := runHiveStdioCases(jobs, cases); err != nil {
		return err
	}
	_, err = fmt.Fprintln(result, "Whole-program cases matched both Hive receipts.")
	return err
}

func requireNewHiveOutput(output string) error {
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		return errors.New("publication requires a new output path")
	}
	return nil
}

func (job *hiveStdioInput) prepare(file *os.File) error {
	job.private = file
	standalone, err := hasNativeHiveTrailer(file)
	if err != nil {
		return err
	}
	job.standalone = standalone
	if standalone {
		if runtime.GOOS != "linux" {
			return errors.New("a native self-contained Hive requires Linux")
		}
		if err := file.Chmod(0700); err != nil {
			return err
		}
		// A writable descriptor prevents executing the staged ELF on Linux.
		return file.Close()
	}
	if !bundlePath(job.source) {
		return errors.New("expected a .hive or self-contained native Hive")
	}
	return nil
}

func runHiveStdioCases(jobs []hiveStdioInput, cases []replacementCase) error {
	vm, err := runningEnginePath()
	if err != nil {
		return err
	}
	return runHiveCasesWithEngine(jobs, cases, vm)
}

func runHiveCasesWithEngine(jobs []hiveStdioInput, cases []replacementCase, vm string) error {
	stage, err := os.MkdirTemp("", "bee-hive-stdio-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(stage)
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	for i, test := range cases {
		for _, job := range jobs {
			if err := runHiveStdioCase(ctx, stage, vm, job, test); err != nil {
				return fmt.Errorf("case %d: %s %w", i+1, job.label, err)
			}
		}
	}
	return nil
}

func runHiveStdioCase(ctx context.Context, stage, vm string, job hiveStdioInput, test replacementCase) error {
	space, err := os.MkdirTemp(stage, "case-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(space)
	path, err := filepath.Abs(job.private.Name())
	if err != nil {
		return err
	}
	argv := []string{vm, "run", "--expect-sha256", job.digest, path}
	if job.standalone {
		argv = []string{path}
	}
	cmd := exec.CommandContext(ctx, argv[0], argv[1:]...)
	configureHiveCaseCancellation(cmd)
	cmd.Dir = space
	// No inherited Hive cwd/cache or receipt-dependent stdout diagnostics.
	env := os.Environ()
	if job.cleanEnv {
		// A release may not rely on the operator's PATH, user
		// profile, installed SDK settings or pre-populated caches.
		env = []string{"PATH=", "HOME=" + space, "TMPDIR=" + space}
		if runtime.GOOS == "windows" {
			env = append(env, "SystemRoot="+os.Getenv("SystemRoot"), "USERPROFILE="+space, "TEMP="+space, "TMP="+space)
		}
	}
	cmd.Env = append(env,
		"B_PROGRAM_DIR="+space, "BPACK_ROOT=", "BPACK_CACHE="+filepath.Join(space, "cache"), "BEE_HIVE_TIMING=")
	cmd.Stdin = strings.NewReader(*test.Input)
	out := &expectedOutput{remaining: *test.Output}
	stderr := &expectedOutput{}
	if test.Stderr != nil {
		stderr.remaining = *test.Stderr
	}
	cmd.Stdout, cmd.Stderr, cmd.WaitDelay = out, stderr, time.Second
	err = cmd.Run()
	switch {
	case ctx.Err() != nil:
		return errors.New("exceeded the time limit")
	case out.different || out.remaining != "":
		return errors.New("stdout differs from the approved result")
	case test.Stderr != nil:
		if stderr.different || stderr.remaining != "" {
			return errors.New("stderr differs from the approved result")
		}
		var exit *exec.ExitError
		if !errors.As(err, &exit) || exit.ExitCode() != 1 {
			return errors.New("did not exit with the approved error status")
		}
	case stderr.different:
		return errors.New("wrote unexpected stderr")
	case err != nil:
		return errors.New("did not run successfully")
	}
	return nil
}
