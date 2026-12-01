package main

import (
	_ "embed"
	"encoding/json"
	"strings"
	"sync"
)

//go:embed source-editions.json
var sourceEditionData []byte

var sourceProfiles = sync.OnceValue(func() map[string]map[string]bool {
	var data struct {
		Editions map[string]int
		Profiles []string
	}
	if err := json.Unmarshal(sourceEditionData, &data); err != nil {
		panic(err)
	}
	profiles := make([]map[string]bool, len(data.Profiles))
	for i, encoded := range data.Profiles {
		profile := map[string]bool{}
		for _, feature := range strings.Fields(encoded) {
			profile[feature] = true
		}
		profiles[i] = profile
	}
	editions := map[string]map[string]bool{}
	for ed, i := range data.Editions {
		editions[ed] = profiles[i]
	}
	return editions
})

func (p *sourceParser) feature(names ...string) {
	for _, name := range names {
		if sourceProfiles()[p.edition][name] {
			return
		}
	}
	p.problem("%s is unavailable in source edition %s", names[0], p.edition)
}
