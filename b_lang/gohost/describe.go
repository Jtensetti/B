// describe prints the exported functions of a Go package as JSON, using Go's own type checker.
// Usage: describe <import path or directory>
// Each function: {"name", "params": [go type], "results": [go type], "variadic": bool}.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/build"
	"go/importer"
	"go/parser"
	"go/token"
	"go/types"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
)

type fn struct {
	Name     string   `json:"name"`
	Params   []string `json:"params"`
	Results  []string `json:"results"`
	Variadic bool     `json:"variadic"`
}

func main() {
	target := os.Args[1]
	local := filepath.IsAbs(target) || strings.HasPrefix(target, "/")
	fset := token.NewFileSet()
	var pkg *types.Package
	var err error
	if len(os.Args) > 2 && os.Args[2] == "--module-export" {
		pkg, err = importLocalModule(target, fset)
	} else if local {
		bp, e := build.ImportDir(target, 0)
		if e != nil {
			fail(e)
		}
		var files []*ast.File
		for _, name := range bp.GoFiles {
			f, e := parser.ParseFile(fset, filepath.Join(target, name), nil, 0)
			if e != nil {
				fail(e)
			}
			files = append(files, f)
		}
		conf := types.Config{Importer: importer.ForCompiler(fset, "source", nil)}
		pkg, err = conf.Check(bp.Name, fset, files, nil)
	} else {
		pkg, err = importer.ForCompiler(fset, "source", nil).Import(target)
	}
	if err != nil {
		fail(err)
	}
	qualifier := func(p *types.Package) string { return p.Name() }
	var out []fn
	scope := pkg.Scope()
	names := scope.Names()
	sort.Strings(names)
	for _, name := range names {
		obj, ok := scope.Lookup(name).(*types.Func)
		if !ok || !obj.Exported() {
			continue
		}
		sig := obj.Type().(*types.Signature)
		if sig.TypeParams().Len() > 0 {
			continue
		}
		f := fn{Name: name, Variadic: sig.Variadic(), Params: []string{}, Results: []string{}}
		for i := 0; i < sig.Params().Len(); i++ {
			f.Params = append(f.Params, wireType(sig.Params().At(i).Type(), qualifier, local, pkg))
		}
		for i := 0; i < sig.Results().Len(); i++ {
			f.Results = append(f.Results, wireType(sig.Results().At(i).Type(), qualifier, local, pkg))
		}
		out = append(out, f)
	}
	json.NewEncoder(os.Stdout).Encode(map[string]any{"package": pkg.Name(), "functions": out})
}

// Resolve files and types using the module's actual dependency graph.
// The Python caller disables network and ambient Go workspaces.
func importLocalModule(target string, fset *token.FileSet) (*types.Package, error) {
	cmd := exec.Command("go", "list", "-mod=readonly", "-deps", "-export", "-json", ".")
	cmd.Dir = target
	raw, err := cmd.Output()
	if err != nil {
		if failure, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("Go module exports: %s", bytes.TrimSpace(failure.Stderr))
		}
		return nil, err
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	exports := map[string]string{}
	root := ""
	for {
		var p struct {
			ImportPath, Export string
			DepOnly            bool
		}
		if err := dec.Decode(&p); err == io.EOF {
			break
		} else if err != nil {
			return nil, err
		}
		exports[p.ImportPath] = p.Export
		if !p.DepOnly {
			root = p.ImportPath
		}
	}
	if root == "" {
		return nil, fmt.Errorf("Go did not return a package for %s", target)
	}
	return importer.ForCompiler(fset, "gc", func(path string) (io.ReadCloser, error) {
		name := exports[path]
		if name == "" {
			return nil, fmt.Errorf("Go did not export %s", path)
		}
		return os.Open(name)
	}).Import(root)
}

// A true Go alias denotes exactly the target type. Resolve it at each
// supported layer so that host code never needs a package qualifier for
// e.g. []privateAlias. Keep distinct named types intact.
func unaliasWire(t types.Type) types.Type {
	plain := types.Unalias(t)
	switch v := plain.(type) {
	case *types.Pointer:
		return types.NewPointer(unaliasWire(v.Elem()))
	case *types.Array:
		return types.NewArray(unaliasWire(v.Elem()), v.Len())
	case *types.Slice:
		return types.NewSlice(unaliasWire(v.Elem()))
	case *types.Map:
		return types.NewMap(unaliasWire(v.Key()), unaliasWire(v.Elem()))
	}
	return plain
}

// The unnamed []byte used by the wire decoder is assignable to a named
// slice with the identical underlying type. This also preserves byte results.
// Actual standard-library time.Time uses its RFC3339 text encoding.
func wireType(t types.Type, qualifier types.Qualifier, local bool, pkg *types.Package) string {
	if named, ok := types.Unalias(t).(*types.Named); ok {
		obj := named.Obj()
		// Local source checks may use a package name rather than its real
		// import path. A local package named time is not the standard one.
		if obj.Pkg() != nil && obj.Pkg().Path() == "time" && (!local || obj.Pkg() != pkg) {
			switch obj.Name() {
			case "Time":
				return "@time.Time"
			case "Duration":
				return "@time.Duration"
			}
		}
		// The standard query type is an ordinary multimap on the wire.
		// An unnamed map argument is assignable to net/url.Values.
		if obj.Pkg() != nil && obj.Pkg().Path() == "net/url" && obj.Name() == "Values" &&
			(!local || obj.Pkg() != pkg) {
			return "@net/url.Values"
		}
		if obj.Pkg() != nil && obj.Pkg().Path() == "net/textproto" && obj.Name() == "MIMEHeader" &&
			(!local || obj.Pkg() != pkg) {
			return "@net/textproto.MIMEHeader"
		}
		if obj.Pkg() != nil && obj.Pkg().Path() == "net/http" && obj.Name() == "Header" &&
			(!local || obj.Pkg() != pkg) {
			return "@net/http.Header"
		}
		if slice, ok := named.Underlying().(*types.Slice); ok &&
			types.Identical(types.Unalias(slice.Elem()), types.Typ[types.Uint8]) {
			return "[]byte"
		}
	}
	return types.TypeString(unaliasWire(t), qualifier)
}

func fail(err error) {
	fmt.Fprintln(os.Stderr, err)
	os.Exit(1)
}
