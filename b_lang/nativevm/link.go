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
			identity := r.APIName
			if identity == "" {
				identity = name
			}
			return identity + "{" + strings.Join(fields, ",") + "}"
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

func functionIndex(p *program) map[string]*stmt {
	result := map[string]*stmt{}
	for i := range p.Statements {
		f := &p.Statements[i]
		if f.Op == "fn" {
			result[f.Name] = f
		}
	}
	return result
}

func checkLinks(p *program, publishing bool) {
	clients := functionIndex(p)
	providers := map[string]map[string]*stmt{}
	for _, alias := range sortedModuleNames(p.Modules) {
		mod := p.Modules[alias]
		if mod == nil || alias == "" || strings.Contains(alias, ".") {
			fail("E_API_SIGNATURE: invalid library %q", alias)
		}
		checkProgramLinks(mod, publishing)
		providers[alias] = functionIndex(mod)
		for _, s := range mod.Statements {
			switch s.Op {
			case "fn", "record", "enum", "unit", "currency", "permit", "let", "example_check", "assert", "import_b":
				for _, e := range []*expr{s.Expression, s.Requires, s.Ensures} {
					if hasIO(e, nil, publishing) {
						fail("E_LIBRARY: %s.%s reads application input", alias, s.Name)
					}
				}
			default:
				fail("E_LIBRARY: %s contains top-level %s; library initialization must consist of declarations", alias, s.Op)
			}
		}
	}
	for _, name := range sortedModuleNames(p.Links) {
		target := p.Links[name]
		alias, member, ok := strings.Cut(target, ".")
		if !ok || p.Modules[alias] == nil {
			fail("E_API_SIGNATURE: missing library for %s", target)
		}
		mod := p.Modules[alias]
		client, provider := clients[name], providers[alias][member]
		if client == nil || provider == nil {
			fail("E_API_SIGNATURE: binding %s to %s requires both functions", name, target)
		}
		if (client.Type == "" && len(client.API) == 0) || (provider.Type == "" && len(provider.API) == 0) {
			fail("E_API_SIGNATURE: %s requires a typed interface", name)
		}
		if !reflect.DeepEqual(signatureOf(p, client), signatureOf(mod, provider)) {
			fail("E_API_SIGNATURE: %s expects %v, %s provides %v", name, signatureOf(p, client), target, signatureOf(mod, provider))
		}
	}
}

func attach(p *program, libs map[string]*program, links map[string]string) {
	// Revalidate previously linked Combs when building a new delivery.
	if len(libs) == 0 && len(links) == 0 && len(p.Modules) == 0 {
		return
	}
	if p.Version == 1 {
		p.LegacyParameters = true
	}
	if p.Modules == nil {
		p.Modules = map[string]*program{}
	}
	if p.Links == nil {
		p.Links = map[string]string{}
	}
	for k, v := range libs {
		p.Modules[k] = v
	}
	for k, v := range links {
		p.Links[k] = v
	}
	p.Version = 3
	checkLinks(p, true)
}

func qualifiedName(alias, fn string) string { return fmt.Sprintf("%s.%s", alias, fn) }

// Import the interfaces the source names, including their record descriptions.
// The library itself remains intact in the artifact and owns all its private names.
func (c *checker) libraryCalls(libs map[string]*program) ([]stmt, map[string]string) {
	wanted := map[string]bool{}
	var find func(*expr)
	find = func(e *expr) {
		if e == nil {
			return
		}
		if e.Op == "invoke" && len(e.Operands) > 0 {
			target := e.Operands[0]
			if target.Op == "attribute" && target.Operands[0].Op == "name" {
				alias := target.Operands[0].Value.(string)
				if libs[alias] != nil {
					wanted[qualifiedName(alias, target.Value.(string))] = true
				}
			}
		}
		for _, child := range e.Operands {
			find(child)
		}
	}
	for _, s := range c.program.Statements {
		find(s.Expression)
		find(s.Requires)
		find(s.Ensures)
	}
	for _, row := range c.parser.pending {
		find(row.cond)
		find(row.value)
	}
	var imported []stmt
	links := map[string]string{}
	for _, alias := range sortedModuleNames(libs) {
		module := libs[alias]
		records := map[string]record{}
		for _, r := range module.Records {
			records[r.Name] = r
		}
		var qualify func(string) string
		qualify = func(t string) string {
			if r, ok := records[t]; ok {
				scoped := qualifiedName(alias, t)
				if _, added := c.records[scoped]; !added {
					c.records[scoped] = nil
					fs := r.Fields
					if r.API != nil {
						fs = r.API
					}
					fields := make([]field, len(fs))
					for i, f := range fs {
						fields[i] = field{f.Name, qualify(f.Type)}
					}
					c.records[scoped] = fields
					key := r.APIName
					if key == "" {
						key = r.Name
					}
					c.program.Records = append(c.program.Records, record{Name: scoped, APIName: key, Fields: fields})
				}
				return scoped
			}
			base, args := descriptor(t)
			if len(args) == 0 {
				return t
			}
			for i, arg := range args {
				args[i] = qualify(arg)
			}
			return base + "[" + strings.Join(args, ", ") + "]"
		}
		for _, f := range module.Statements {
			n := qualifiedName(alias, f.Name)
			if f.Op != "fn" || !wanted[n] {
				continue
			}
			result := f.Type
			if len(f.API) == len(f.Parameters)+1 {
				result = f.API[0]
			}
			params := make([]field, len(f.Parameters))
			for i, p := range f.Parameters {
				t := p.Type
				if len(f.API) == len(f.Parameters)+1 {
					t = f.API[i+1]
				}
				params[i] = field{p.Name, qualify(t)}
			}
			interfaceExpr := literal(nil)
			if f.Expression != nil && f.Expression.Op == "native_cabi_v1" {
				// This is an in-memory checker interface, not an emitted function.
				// Preserve the ABI shape so calls can prove constant bounds.
				interfaceExpr = f.Expression
			}
			imported = append(imported, stmt{Op: "fn", Name: n, Type: qualify(result), Parameters: params, Expression: interfaceExpr})
			links[n] = n
		}
	}
	return imported, links
}
