package main

import (
	"bytes"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestStandaloneLinkedProgramCanServeRepeatedCalls(t *testing.T) {
	const child = "BEE_STANDALONE_SERVE_TEST"
	if os.Getenv(child) != "" {
		os.Args = []string{os.Args[0], "--serve"}
		os.Exit(run())
	}
	provider := &program{
		Schema: "bir", Version: 2, Rules: 1, Edition: "0.38",
		Statements: []stmt{{
			Op: "fn", Name: "shift", Type: "Int",
			Parameters: []field{{Name: "position", Type: "Int"}, {Name: "delta", Type: "Int"}},
			Expression: &expr{Op: "add", Type: "Int", Operands: []*expr{
				{Op: "name", Type: "Int", Value: "position"},
				{Op: "name", Type: "Int", Value: "delta"},
			}},
		}},
	}
	interfaceFunction := stmt{
		Op: "fn", Name: "player.shift", Type: "Int",
		Parameters: []field{{Name: "position", Type: "Int"}, {Name: "delta", Type: "Int"}},
		Expression: &expr{Op: "literal", Value: nil},
	}
	facade := &program{
		Schema: "bir", Version: 3, Rules: 1, Edition: "0.38",
		Statements: []stmt{interfaceFunction},
		Modules: map[string]*program{"player": provider},
		Links: map[string]string{"player.shift": "player.shift"},
	}
	raw, err := json.Marshal(facade)
	if err != nil {
		t.Fatal(err)
	}
	selfPath, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	self, err := os.Open(selfPath)
	if err != nil {
		t.Fatal(err)
	}
	defer self.Close()
	name := "player-server"
	if runtime.GOOS == "windows" {
		name += ".exe"
	}
	server := filepath.Join(t.TempDir(), name)
	if err := pack(self, raw, server); err != nil {
		t.Fatal(err)
	}
	input := strings.Join([]string{
		`{"name":"player.shift","args":[5,10]}`,
		`{"name":"player.shift","args":["bad",1]}`,
		`{"name":"player.shift","args":[3,5]}`,
	}, "\n") + "\n"
	command := exec.Command(server, "-test.run=^TestStandaloneLinkedProgramCanServeRepeatedCalls$")
	command.Env = append(os.Environ(), child+"=1")
	command.Stdin = strings.NewReader(input)
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("standalone server failed: %v: %s", err, output)
	}
	decoder := json.NewDecoder(bytes.NewReader(output))
	var replies []serverReply
	for {
		var reply serverReply
		if err := decoder.Decode(&reply); err == io.EOF {
			break
		} else if err != nil {
			t.Fatal(err)
		}
		replies = append(replies, reply)
	}
	if len(replies) != 3 || string(replies[0].Value) != "15" || replies[0].Error != "" ||
		replies[1].Error == "" || string(replies[2].Value) != "8" || replies[2].Error != "" {
		t.Fatalf("unexpected replies: %s", output)
	}
}
