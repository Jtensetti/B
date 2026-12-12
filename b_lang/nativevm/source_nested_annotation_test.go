package main

import "testing"

func TestAnnotationFollowsResolvedTypesWithoutLooping(t *testing.T) {
	c := checker{
		records: map[string][]field{
			"Batch":   {{Name: "rows", Type: "List[Option[Tree]]"}},
			"Counter": {{Name: "n", Type: "Int"}},
		},
		enums: map[string]enumDecl{
			"Tree": {Variants: []enumVariant{
				{Name: "Branch", Fields: []field{{Name: "next", Type: "Tree"}}},
				{Name: "Leaf", Fields: []field{{Name: "values", Type: "Dict[Text, Float]"}}},
			}},
			"Chain": {Variants: []enumVariant{
				{Name: "Stop"},
				{Name: "More", Fields: []field{{Name: "next", Type: "Option[Chain]"}}},
			}},
		},
	}
	for typ, want := range map[string]bool{
		"Batch": true, "Tree": true, "List[Batch]": true,
		"Counter": false, "Chain": false, "Option[Chain]": false,
		"Any": false, "Dict[Text, List[Int]]": false,
	} {
		if got := c.carriesPlainFloat(typ); got != want {
			t.Errorf("%s: carries Float = %t, want %t", typ, got, want)
		}
	}
}
