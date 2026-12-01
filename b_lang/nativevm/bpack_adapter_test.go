package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestBuildPackageWithPrivateAdapter(t *testing.T) {
	root := t.TempDir()
	write := func(name, contents string) string {
		t.Helper()
		path := filepath.Join(root, name)
		if err := os.WriteFile(path, []byte(contents), 0644); err != nil {
			t.Fatal(err)
		}
		return path
	}
	exe, err := os.CreateTemp(t.TempDir(), "engine")
	if err != nil {
		t.Fatal(err)
	}
	defer exe.Close()
	upstream := write("rates.bee", "fn fee_cents(x: Int) -> Int pure = x * 200\n")
	provider := filepath.Join(root, "rates.bir")
	nativeBuild(exe, "build", []string{upstream, "--target", "bir", "-o", provider})
	client := write("client.bee", "fn price(x: Int) -> Int = x\nprint price(7)\n")
	out := filepath.Join(root, "client.bpack")
	adapter := write("adapt.bee", "fn fee(x: Int) -> Int pure = div_euclid(upstream.fee_cents(x), 100)\n")
	const manifest = "[language]\nedition='0.1'\n[libraries]\nrates='rates.bir'\n[bindings]\nprice='rates.fee'\n[compatibility]\nexamples='checks.json'\n[adapters]\nrates='adapt.bee'\n"
	write("b.toml", manifest)
	write("checks.json", `{"rates.fee":[{"args":[7],"output":14}]}`)
	build := func(output string) { nativeBuild(exe, "build", []string{client, "--target", "bpack", "-o", output}) }
	rejected := func(output, want string) {
		t.Helper()
		defer func() {
			got, ok := recover().(fault)
			if !ok || !strings.Contains(got.msg, want) {
				t.Fatalf("want %s, got %v", want, got)
			}
		}()
		build(output)
	}
	build(out)
	prior := readFile(out)
	rejected(adapter, "E_OUTPUT")
	write("client.bee.api-lock.json", "{}")
	rejected(out, "E_API_CONTRACT")
	if err := os.Remove(client + ".api-lock.json"); err != nil {
		t.Fatal(err)
	}
	write("b.toml", manifest+"typo='adapt.bee'\n")
	rejected(out, "E_LIBRARY")
	write("b.toml", manifest)
	write("adapt.bee", "fn fee(x: Int) -> Int pure = upstream.fee_cents(x)\n")
	rejected(out, "E_API_BEHAVIOR")
	if !bytes.Equal(prior, readFile(out)) {
		t.Fatal("a rejected adapter replaced the working package")
	}
	for _, path := range []string{client, adapter, provider, upstream, filepath.Join(root, "b.toml")} {
		if err := os.Remove(path); err != nil {
			t.Fatal(err)
		}
	}
	p, _, err := readCompact(out)
	if err != nil {
		t.Fatal(err)
	}
	if p.Edition != "0.1" || p.Modules["rates"].Edition != currentSourceEdition {
		t.Fatal("client and adapter must retain their own editions")
	}
	var answer bytes.Buffer
	execute(p, strings.NewReader(""), &answer)
	if answer.String() != "14\n" {
		t.Fatal(answer.String())
	}
}
