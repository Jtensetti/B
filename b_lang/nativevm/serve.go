package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"io"
	"strings"
)

type serverReply struct {
	Value json.RawMessage `json:"value,omitempty"`
	Error string          `json:"error,omitempty"`
}

func respond(m *machine, p *program, line []byte) (answer serverReply) {
	defer func() {
		if a := recover(); a != nil {
			if f, ok := a.(fault); ok {
				answer = serverReply{Error: f.msg}
			} else {
				answer = serverReply{Error: fmt.Sprint(a)}
			}
		}
	}()
	var q struct {
		Name string
		Args json.RawMessage
	}
	if err := json.Unmarshal(line, &q); err != nil {
		fail("E_API_CALL: %v", err)
	}
	if _, ok := p.Links[q.Name]; !ok {
		fail("E_API_CALL: missing binding %s", q.Name)
	}
	args, ok := parseJSON(string(q.Args)).([]any)
	if !ok {
		fail("E_API_CALL: expected a list of arguments")
	}
	result := m.call(functionIn(p, q.Name), args)
	return serverReply{Value: json.RawMessage(render(result, "compact"))}
}
func serve(p *program, in io.Reader, out io.Writer) {
	m := instantiate(p, bufio.NewReader(strings.NewReader("")), io.Discard)
	reader := bufio.NewReader(in)
	enc := json.NewEncoder(out)
	for {
		line, err := reader.ReadBytes('\n')
		if len(line) > 0 {
			if werr := enc.Encode(respond(m, p, line)); werr != nil {
				fail("E_IO: %v", werr)
			}
		}
		if err == io.EOF {
			return
		}
		if err != nil {
			fail("E_IO: %v", err)
		}
	}
}
