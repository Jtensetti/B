//go:build !linux && !darwin

package main

import "os/exec"

// Keep the standard process-only cancellation on these hosts.
func configureHiveCaseCancellation(*exec.Cmd) {}
