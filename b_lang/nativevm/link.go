package main

import (
	"fmt"
	"reflect"
	"sort"
	"strings"
)

func functionIn(p *program, name string) *stmt {
	for i := range p.Statements {
		s := &p.Statements[i]
		if s.Op == "fn" && s.Name == name {
			return s
		}
	}
	return nil
}

func abiType(p *program, name string, seen map[string]bool) string {
	if seen[name] {
		return "@" + name
	}
	for _, r := range p.Records {
		if r.Name == name {
			seen[name] = true
			defer delete(seen, name)
			fields := []string{}
			fs := r.Fields
			if r.API != nil {
				fs = r.API
			}
			for _, f := range fs {
				fields = append(fields, f.Name+":"+abiType(p, f.Type, seen))
			}
			sort.Strings(fields)
			return name + "{" + strings.Join(fields, ",") + "}"
		}
	}
	base, args := descriptor(name)
	if len(args) == 0 {
		return name
	}
	for i, arg := range args {
		args[i] = abiType(p, arg, seen)
	}
	return base + "[" + strings.Join(args, ",") + "]"
}

func signatureOf(p *program, f *stmt) []string {
	if f.API != nil {
		if len(f.API) != len(f.Parameters)+1 {
			fail("E_API_SIGNATURE: malformed interface for %s", f.Name)
		}
		types := make([]string, len(f.API))
		for i, t := range f.API {
			types[i] = abiType(p, t, map[string]bool{})
		}
		return types
	}
	types := []string{abiType(p, f.Type, map[string]bool{})}
	for _, x := range f.Parameters {
		types = append(types, abiType(p, x.Type, map[string]bool{}))
	}
	return types
}

func checkLinks(p *program) {
	for alias, mod := range p.Modules {
		if mod == nil || alias == "" || strings.Contains(alias, ".") {
			fail("E_API_SIGNATURE: invalid library %q", alias)
		}
		checkProgram(mod)
		for _, s := range mod.Statements {
			switch s.Op {
			case "fn", "record", "unit", "currency", "permit", "let", "example_check", "assert":
				for _, e := range []*expr{s.Expression, s.Requires, s.Ensures} {
					if hasIO(e, nil) {
						fail("E_LIBRARY: %s.%s reads application input", alias, s.Name)
					}
				}
			default:
				fail("E_LIBRARY: %s contains top-level %s; library initialization must consist of declarations", alias, s.Op)
			}
		}
	}
	for name, target := range p.Links {
		alias, member, ok := strings.Cut(target, ".")
		if !ok || p.Modules[alias] == nil {
			fail("E_API_SIGNATURE: missing library for %s", target)
		}
		mod := p.Modules[alias]
		client, provider := functionIn(p, name), functionIn(mod, member)
		if client == nil || provider == nil {
			fail("E_API_SIGNATURE: binding %s to %s requires both functions", name, target)
		}
		if client.Type == "" || provider.Type == "" {
			fail("E_API_SIGNATURE: %s requires a typed interface", name)
		}
		if !reflect.DeepEqual(signatureOf(p, client), signatureOf(mod, provider)) {
			fail("E_API_SIGNATURE: %s expects %v, %s provides %v", name, signatureOf(p, client), target, signatureOf(mod, provider))
		}
	}
}

func attach(p *program, libs map[string]*program, links map[string]string) {
	if len(libs) == 0 && len(links) == 0 {
		return
	}
	if p.Version == 1 {
		fail("E_API_SIGNATURE: legacy BIR 1 has no checked function ABI; rebuild source to link libraries")
	}
	if p.Modules == nil {
		p.Modules = map[string]*program{}
	}
	if p.Links == nil {
		p.Links = map[string]string{}
	}
	for k, v := range libs {
		if _, ok := p.Modules[k]; ok {
			fail("E_LIBRARY: duplicate module %s", k)
		}
		p.Modules[k] = v
	}
	for k, v := range links {
		if _, ok := p.Links[k]; ok {
			fail("E_LIBRARY: duplicate binding %s", k)
		}
		p.Links[k] = v
	}
	p.Version = 3
	checkLinks(p)
}

func qualifiedName(alias, fn string) string { return fmt.Sprintf("%s.%s", alias, fn) }
