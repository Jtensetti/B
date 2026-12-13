//go:build bee_go_host

package main

import (
	"encoding/json"
	"fmt"
	"math"
	"math/big"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

// A subprocess of this test binary acts as an otherwise ordinary worker.
// Echo its exact dispatch name, arguments and call count back across the pipe.
func init() {
	if dir := os.Getenv("BEE_TEST_GO_PEER"); dir == "" || filepath.Dir(os.Args[0]) != dir {
		return
	}
	input := json.NewDecoder(os.Stdin)
	output := json.NewEncoder(os.Stdout)
	for count := 1; ; count++ {
		var req struct {
			Fn   string
			Args json.RawMessage
		}
		if input.Decode(&req) != nil {
			os.Exit(0)
		}
		switch req.Fn {
		case "SuccessNil":
			fmt.Println(`{"ok":true,"value":null}`)
		case "Crash":
			os.Exit(3)
		case "Truncate":
			fmt.Print(`{"ok":true,"value":null}`)
			os.Exit(0)
		case "Malformed":
			fmt.Println(`{"ok":false}`)
		case "Failure":
			fmt.Println(`{"ok":false,"error":"bad batch"}`)
		case "Stay":
			fmt.Println(`{"ok":true,"value":null}`)
			time.Sleep(time.Minute)
		default:
			output.Encode(map[string]any{"ok": true, "value": []any{req.Fn, req.Args, count}})
		}
	}
}

func goPeerFile(name string) string {
	if runtime.GOOS == "windows" {
		return name + ".exe"
	}
	return name
}

func goTestWorkers(t *testing.T) *goWorkers {
	t.Helper()
	dir := t.TempDir()
	t.Setenv("BEE_TEST_GO_PEER", dir)
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"go-0", "go-combined"} {
		target := filepath.Join(dir, goPeerFile(name))
		if err := os.Link(exe, target); err != nil {
			data, err := os.ReadFile(exe)
			if err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(target, data, 0755); err != nil {
				t.Fatal(err)
			}
		}
	}
	w := newGoWorkers(dir)
	t.Cleanup(w.close)
	return w
}

func expectGoFault(t *testing.T, want string, operation func()) {
	t.Helper()
	defer func() {
		got, ok := recover().(fault)
		if !ok || !strings.Contains(got.msg, want) {
			t.Fatalf("expected fault containing %q, got %#v", want, got)
		}
	}()
	operation()
}

func TestGoWorkerDispatch(t *testing.T) {
	w := goTestWorkers(t)
	t.Setenv("PATH", "")
	individual, shared := goPeerFile("go-0"), goPeerFile("go-combined")
	check := func(label, method, file string, args []any, expected string) {
		t.Helper()
		actual, problem := w.call(label, method, file, args)
		if problem != "" || render(actual, "compact") != expected {
			t.Fatalf("%s: %v %q", method, actual, problem)
		}
	}
	obj := newObject()
	obj.set("x\n", []any{true, nil, integer(9)})
	obj.set("a", "Å🐝")
	check("./local", "Read", individual, []any{obj}, `["Read",[{"x\n":[true,null,9],"a":"Å🐝"}],1]`)
	check("strings", "Cut", shared, []any{"a-b", "-"}, `["strings:Cut",["a-b","-"],1]`)
	check("encoding/hex", "outputs.Decode", shared, nil, `["encoding/hex:outputs.Decode",[],2]`)
	if v, msg := w.call("./local", "Failure", individual, nil); v != nil || msg != "Go ./local.Failure: bad batch" {
		t.Fatal(v, msg)
	}
	bigText := strings.Repeat("x", 130000)
	check("./local", "outputs.Long", individual, []any{bigText}, `["outputs.Long",["`+bigText+`"],3]`)
	workers := w.active
	w.close()
	w.close()
	for _, worker := range workers {
		if worker.cmd.ProcessState == nil || !worker.cmd.ProcessState.Success() {
			t.Fatal("worker was not reaped on EOF")
		}
	}
	expectGoFault(t, "closed", func() { w.call("p", "Other", individual, nil) })
}

func TestGoWorkerConnectionFailure(t *testing.T) {
	for _, method := range []string{"Crash", "Truncate", "Malformed"} {
		t.Run(method, func(t *testing.T) {
			w := goTestWorkers(t)
			expectGoFault(t, "B run: Go", func() { w.call("p", method, goPeerFile("go-0"), nil) })
		})
	}
	w := goTestWorkers(t)
	expectGoFault(t, "Go bridge failed", func() { w.call("p", "Read", goPeerFile("go-404"), nil) })
}

func TestGoWorkerShutdown(t *testing.T) {
	w := goTestWorkers(t)
	file := goPeerFile("go-0")
	if v, msg := w.call("p", "Stay", file, nil); v != nil || msg != "" {
		t.Fatal(v, msg)
	}
	worker := w.active[file]
	done := make(chan struct{})
	go func() { w.close(); close(done) }()
	select {
	case <-done:
		if worker.cmd.ProcessState == nil || worker.cmd.ProcessState.Success() {
			t.Fatal("uncooperative worker not terminated")
		}
	case <-time.After(10 * time.Second):
		worker.cmd.Process.Kill()
		t.Fatal("shutdown blocked")
	}
}

func TestGoWorkerWireValues(t *testing.T) {
	value, problem := decodeGoReply(`{"value":{"v2":18446744073709551615,"v1":[-0,-9223372036854775808,0]},"ok":true}`)
	obj := value.(*object)
	if problem != nil || strings.Join(obj.keys, ",") != "v2,v1" {
		t.Fatal("lost order")
	}
	max, _ := obj.lookup("v2")
	list, _ := obj.lookup("v1")
	row := list.([]any)
	if max.(*big.Int).String() != "18446744073709551615" || !math.Signbit(row[0].(float64)) || row[1].(*big.Int).String() != "-9223372036854775808" || row[2].(*big.Int).Sign() != 0 {
		t.Fatal(value)
	}
	for _, bad := range []string{
		`null`, `{}`, `{"ok":1,"value":"x"}`, `{"ok":false,"value":0}`, `{"ok":true,"error":false}`,
		`{"ok":false,"error":null}`, `{"ok":false,"error":"oops","value":2}`, `{"ok":true,"value":1}{}`,
		`{"ok":true,"value":"\ud800"}`, `{"ok":true,"value":"` + "\xff" + `"}`, `{"ok":true,"value":1e9999}`,
		`{"ok":true,"value":{"a":1,"a":2}}`, `{"ok":false,"ok":true,"value":0}`, `{"ok":true,"value":[1,}`,
	} {
		expectGoFault(t, "invalid response", func() { decodeGoReply(bad) })
	}
}

func TestGoWorkerCatalog(t *testing.T) {
	const src = "../../go/b-go-host/main.go"
	if _, err := os.Stat(src); os.IsNotExist(err) {
		t.Skip("catalog source absent from VM-only checkout")
	}
	dir := t.TempDir()
	file := goPeerFile("go-stdlib")
	build := exec.Command("go", "build", "-buildvcs=false", "-o", filepath.Join(dir, file), src)
	build.Env = append(os.Environ(), "GOWORK=off", "GOPROXY=off", "CGO_ENABLED=0")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	w := newGoWorkers(dir)
	defer w.close()
	t.Setenv("PATH", "")
	if v, msg := w.call("strings", "ToUpper", file, []any{"räv"}); v != "RÄV" || msg != "" {
		t.Fatal(v, msg)
	}
	if v, msg := w.call("math", "RoundToEven", file, []any{-0.2}); !math.Signbit(v.(float64)) || msg != "" {
		t.Fatal(v, msg)
	}
	expectGoFault(t, "B run: Go: ", func() { w.call("regexp", "MatchString", file, []any{"[", "x"}) })
}
