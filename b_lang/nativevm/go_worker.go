//go:build bee_go_host

package main

import (
	"bufio"
	"encoding/json"
	"io"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
	"unicode/utf8"
)

// A runner owns the processes for exactly one execution. Combined and
// catalog packages share a pipe, with one request in flight per worker.
type goWorkers struct {
	root   string
	mu     sync.Mutex
	active map[string]*goWorker
}

type goWorker struct {
	cmd     *exec.Cmd
	input   io.WriteCloser
	output  io.ReadCloser
	replies *bufio.Reader
	mu      sync.Mutex
}

func newGoWorkers(root string) *goWorkers {
	dir, err := filepath.Abs(root)
	if err != nil {
		fail("B run: Go bridge failed: %v", err)
	}
	return &goWorkers{root: dir, active: make(map[string]*goWorker)}
}

func (w *goWorkers) worker(file string) *goWorker {
	w.mu.Lock()
	defer w.mu.Unlock()
	if w.active == nil {
		fail("B run: Go bridge is closed")
	}
	if worker := w.active[file]; worker != nil {
		return worker
	}
	// The verified route supplies an executable basename. Never search PATH.
	cmd := exec.Command(filepath.Join(w.root, file))
	cmd.Stderr = os.Stderr
	input, err := cmd.StdinPipe()
	if err != nil {
		fail("B run: Go bridge failed: %v", err)
	}
	output, err := cmd.StdoutPipe()
	if err != nil {
		input.Close()
		fail("B run: Go bridge failed: %v", err)
	}
	if err := cmd.Start(); err != nil {
		input.Close()
		output.Close()
		fail("B run: Go bridge failed: %v", err)
	}
	worker := &goWorker{cmd: cmd, input: input, output: output, replies: bufio.NewReader(output)}
	w.active[file] = worker
	return worker
}

// Closing the pipes also unblocks in-flight I/O. Bound shutdown for workers
// which ignore EOF, without imposing a deadline on ordinary library calls.
func (w *goWorkers) close() {
	w.mu.Lock()
	workers := w.active
	w.active = nil
	w.mu.Unlock()
	if len(workers) == 0 {
		return
	}
	for _, worker := range workers {
		worker.input.Close()
		worker.output.Close()
	}
	timer := time.AfterFunc(2*time.Second, func() {
		for _, worker := range workers {
			worker.cmd.Process.Kill()
		}
	})
	defer timer.Stop()
	for _, worker := range workers {
		worker.cmd.Wait()
	}
}

func (w *goWorkers) call(label, method, file string, args []any) (any, string) {
	var request strings.Builder
	kind := strings.TrimSuffix(file, ".exe")
	if kind == "go-stdlib" {
		request.WriteString(`{"package":`)
		quoteInto(&request, label, false)
		request.WriteString(`,"method":`)
		quoteInto(&request, method, false)
	} else {
		request.WriteString(`{"fn":`)
		if kind == "go-combined" {
			quoteInto(&request, label+":"+method, false)
		} else {
			quoteInto(&request, method, false)
		}
	}
	request.WriteString(`,"args":`)
	renderJSONInto(&request, args, "compact", ",", ":")
	request.WriteString("}\n")
	worker := w.worker(file)
	worker.mu.Lock()
	defer worker.mu.Unlock()
	if _, err := io.WriteString(worker.input, request.String()); err != nil {
		fail("B run: Go bridge failed: %v", err)
	}
	line, err := worker.replies.ReadString('\n')
	if err != nil {
		fail("B run: Go host for %s closed the connection: %v", label, err)
	}
	value, problem := decodeGoReply(line)
	if problem == nil {
		return value, ""
	}
	// Catalog failures are boundary errors. Only the generated package
	// protocol exposes catchable Go errors to Bee's "on error" handling.
	if kind == "go-stdlib" {
		fail("B run: Go: %s", *problem)
	}
	return nil, "Go " + label + "." + method + ": " + *problem
}

func badGoReply() { fail("B run: Go bridge failed: invalid response from Go adapter") }

func decodeGoReply(line string) (any, *string) {
	if !utf8.ValidString(line) || !jsonScalarEscapes(line) {
		badGoReply()
	}
	d := json.NewDecoder(strings.NewReader(line))
	d.UseNumber()
	reply, ok := goReplyValue(d).(*object)
	if _, err := d.Token(); !ok || err != io.EOF || len(reply.keys) != 2 {
		badGoReply()
	}
	status, _ := reply.lookup("ok")
	success, ok := status.(bool)
	if !ok {
		badGoReply()
	}
	if success {
		value, present := reply.lookup("value")
		if !present {
			badGoReply()
		}
		return value, nil
	}
	problem, _ := reply.lookup("error")
	message, ok := problem.(string)
	if !ok {
		badGoReply()
	}
	return nil, &message
}

// Preserve map order and integer precision. The Go JSON encoder can spell
// floating negative zero as -0, which the ordinary Bee JSON reader treats
// as an integer. Preserve its sign at every depth on this wire only.
func goReplyValue(d *json.Decoder) any {
	tok, err := d.Token()
	if err != nil {
		badGoReply()
	}
	switch t := tok.(type) {
	case json.Number:
		if t == "-0" {
			return math.Copysign(0, -1)
		}
		n := number(t)
		if f, ok := n.(float64); ok && math.IsInf(f, 0) {
			badGoReply()
		}
		return n
	case json.Delim:
		switch t {
		case '[':
			values := []any{}
			for d.More() {
				values = append(values, goReplyValue(d))
			}
			if end, err := d.Token(); err != nil || end != json.Delim(']') {
				badGoReply()
			}
			return values
		case '{':
			o := newObject()
			for d.More() {
				key, err := d.Token()
				name, ok := key.(string)
				if err != nil || !ok {
					badGoReply()
				}
				if _, exists := o.lookup(name); exists {
					badGoReply()
				}
				o.set(name, goReplyValue(d))
			}
			if end, err := d.Token(); err != nil || end != json.Delim('}') {
				badGoReply()
			}
			return o
		}
		badGoReply()
	}
	return tok
}
