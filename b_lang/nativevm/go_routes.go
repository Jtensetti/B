//go:build bee_go_host

package main

// --go-linked replaces just this file in a temporary build overlay.
// Ordinary native hosts cannot resolve in-process Go symbols.
const linkedGoOnly = false

var linkedGoRoutes map[string]goLinkedEntry
