//go:build bee_toolchain_v2 && !bee_pure_runner

package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
)

// The compiler asks for local dependencies. Only the driver touches files.
// Every child is compiled in an independent scope, before its parent sees
// the exported signatures. Compiled libraries keep their v3 ABI boundaries.
type moduleRequest struct {
	Alias string `json:"alias"`
	Path  string `json:"path"`
	Line  int    `json:"line"`
}

type moduleSignature struct {
	Owner  string   `json:"owner"`
	Name   string   `json:"name"`
	Args   []string `json:"args"`
	Result string   `json:"result"`
	Effect bool     `json:"effect"`
}
type moduleScope struct {
	Aliases   []string          `json:"aliases"`
	Functions []moduleSignature `json:"functions"`
}

func moduleType(t string) bool {
	switch t {
	case "Int", "Bool", "Text", "Any", "Float":
		return true
	}
	base, params := descriptor(t)
	switch base {
	case "List", "Option":
		return len(params) == 1 && moduleType(params[0])
	case "Dict":
		return len(params) == 2 && params[0] == "Text" && moduleType(params[1])
	}
	return false
}

// Only expose interfaces the Bee checker knows how to check in full.
// Neither a record type nor a function with a different wire-level ABI
// may be silently weakened to Any.
func moduleInterface(alias string, f stmt) (moduleSignature, bool) {
	if f.Op != "fn" || !ident(f.Name) || strings.HasPrefix(f.Name, "__m_") || !moduleType(f.Type) {
		return moduleSignature{}, false
	}
	api := moduleSignature{alias, f.Name, []string{}, f.Type, false}
	if len(f.API) != 0 && (len(f.API) != 1+len(f.Parameters) || f.API[0] != f.Type) {
		return moduleSignature{}, false
	}
	for i, p := range f.Parameters {
		if !moduleType(p.Type) || (len(f.API) != 0 && f.API[i+1] != p.Type) {
			return moduleSignature{}, false
		}
		api.Args = append(api.Args, p.Type)
	}
	return api, true
}

func visitFunctions(statements []stmt, replace func(string) string) {
	var visit func(*expr)
	visit = func(e *expr) {
		if e == nil {
			return
		}
		if e.Op == "name" && e.Type == "Function" {
			if name, ok := e.Value.(string); ok {
				e.Value = replace(name)
			}
		}
		for _, arg := range e.Operands {
			visit(arg)
		}
	}
	for _, s := range statements {
		visit(s.Expression)
		visit(s.Requires)
		visit(s.Ensures)
	}
}

func modulePrefix(alias string) string { return "__m_" + alias + "__" }

func namespaceFunctions(alias string, p *program) []stmt {
	if len(p.Records) > 0 || len(p.Enums) > 0 {
		fail("E_IMPORT: %s requires record or enum imports", alias)
	}
	names := map[string]bool{}
	for _, f := range p.Statements {
		if f.Op == "permit" {
			continue
		}
		if f.Op != "fn" || hasIO(f.Expression, nil, true) || hasIO(f.Requires, nil, true) || hasIO(f.Ensures, nil, true) {
			fail("E_IMPORT: %s must contain only function declarations without input", alias)
		}
		names[f.Name] = true
	}
	prefix := modulePrefix(alias)
	visitFunctions(p.Statements, func(name string) string {
		if names[name] {
			return prefix + name
		}
		return name
	})
	for i, s := range p.Statements {
		if s.Op == "fn" {
			p.Statements[i].Name = prefix + s.Name
		}
	}
	return p.Statements
}

func (c beeCompiler) compile(file, source, edition string, libs map[string]*program) (*program, map[string]string) {
	graph := moduleGraph{beeCompiler: c, active: map[string]bool{}, snapshots: map[string]string{}}
	return graph.unit(file, source, libs)
}

type moduleGraph struct {
	beeCompiler
	active    map[string]bool
	snapshots map[string]string
	expanded  int
}

// Only the driver may initiate compiler requests with metadata framing.
func reservedCompilerInput(source string) bool {
	first, _, _ := strings.Cut(source, "\n")
	switch strings.TrimSuffix(first, "\r") {
	case "@bee-modules/1", "@bee-spans/1":
		return true
	}
	return false
}

func (g *moduleGraph) unit(file, source string, libs map[string]*program) (*program, map[string]string) {
	canonical, err := filepath.EvalSymlinks(file)
	if err == nil {
		canonical, err = filepath.Abs(canonical)
	}
	if err != nil {
		fail("E_IMPORT: %v", err)
	}
	if g.active[canonical] {
		fail("E_IMPORT_CYCLE: %s", file)
	}
	g.expanded++
	if len(g.active) >= 128 || g.expanded > 1024 {
		fail("E_IMPORT: module expansion limit exceeded")
	}
	g.active[canonical] = true
	defer delete(g.active, canonical)
	source = strings.TrimPrefix(source, "\ufeff")
	if reservedCompilerInput(source) {
		fail("E_SOURCE: invalid module source")
	}
	raw := g.invoke(source)
	var request struct {
		Imports []moduleRequest `json:"imports"`
	}
	if err := json.Unmarshal(raw, &request); err != nil {
		fail("E_BIR: %v", err)
	}
	if len(request.Imports) == 0 && len(libs) == 0 {
		p, _ := g.decode(file, source, raw)
		return p, nil
	}
	scope := moduleScope{Aliases: []string{}, Functions: []moduleSignature{}}
	names := map[string]bool{}
	interfaces := map[string]string{}
	add := func(alias string, p *program, local bool) {
		if !ident(alias) || names[alias] || strings.HasPrefix(alias, "__m_") {
			fail("E_NAME: invalid or duplicate module alias %s", alias)
		}
		names[alias] = true
		scope.Aliases = append(scope.Aliases, alias)
		for _, f := range p.Statements {
			api, ok := moduleInterface(alias, f)
			if !ok {
				continue
			}
			key := modulePrefix(alias) + f.Name
			if _, exists := interfaces[key]; exists {
				fail("E_NAME: ambiguous qualified function %s", key)
			}
			interfaces[key] = key
			if !local {
				interfaces[key] = qualifiedName(alias, f.Name)
			}
			scope.Functions = append(scope.Functions, api)
		}
	}
	for _, alias := range sortedModuleNames(libs) {
		p := libs[alias]
		if usesNativeProvider(p) {
			fail("E_LIBRARY: native interfaces are not supported by this compiler")
		}
		add(alias, p, false)
	}
	var prelude, stubs []stmt
	for _, req := range request.Imports {
		rel := req.Path
		if rel == "" || filepath.IsAbs(rel) || filepath.VolumeName(rel) != "" {
			fail("E_IMPORT: expected a relative module path")
		}
		base := filepath.Base(rel)
		if ext := filepath.Ext(base); ext == "" || ext == "." || ext == base {
			rel += ".bee"
		}
		path := filepath.Join(filepath.Dir(file), rel)
		if !sourcePath(path) {
			fail("E_IMPORT: expected a Bee source module")
		}
		body, seen := g.snapshots[path]
		if !seen {
			st, err := os.Stat(path)
			if err != nil || !st.Mode().IsRegular() {
				fail("E_IMPORT: cannot read module %s", path)
			}
			var data []byte
			if g.capture != nil {
				data = g.capture(path)
			} else {
				data, err = os.ReadFile(path)
			}
			if err != nil {
				fail("E_IMPORT: %v", err)
			}
			body = string(data)
			g.snapshots[path] = body
			g.inputs[path] = true
		}
		child, _ := g.unit(path, body, nil)
		add(req.Alias, child, true)
		prelude = append(prelude, namespaceFunctions(req.Alias, child)...)
	}
	data, err := json.Marshal(scope)
	if err != nil {
		fail("E_BIR: %v", err)
	}
	p, _ := g.decode(file, source, g.invoke("@bee-modules/1\n"+string(data)+"\n"+source))
	links := map[string]string{}
	visitFunctions(p.Statements, func(name string) string {
		if target, ok := interfaces[name]; ok && name != target {
			links[target] = target
			return target
		}
		return name
	})
	for _, alias := range sortedModuleNames(libs) {
		for _, f := range libs[alias].Statements {
			name := qualifiedName(alias, f.Name)
			if f.Op == "fn" && links[name] != "" {
				stubs = append(stubs, stmt{Op: "fn", Name: name, Type: f.Type, Parameters: f.Parameters, Expression: &expr{Op: "literal"}})
			}
		}
	}
	p.Statements = append(append(stubs, prelude...), p.Statements...)
	return p, links
}
