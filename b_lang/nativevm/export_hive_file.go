package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const exportHiveFileUsage = "bvm export-hive-file [--standalone | --embedded-native] --target OS/ARCH --expect-sha256 HEX INPUT MEMBER -o NEW"

func exportHiveFile(args []string) error {
	standalone, embedded := false, false
	if len(args) > 0 {
		standalone = args[0] == "--standalone"
		embedded = args[0] == "--embedded-native"
		if standalone || embedded {
			args = args[1:]
		}
	}
	if len(args) != 8 || args[0] != "--target" || args[2] != "--expect-sha256" ||
		args[6] != "-o" || (!standalone && !bundlePath(args[4])) || !localBundlePath(args[5]) {
		return fmt.Errorf("E_USAGE: %s", exportHiveFileUsage)
	}
	host, arch, ok := strings.Cut(args[1], "/")
	digest := strings.ToLower(args[3])
	if !ok || !validExportTargetPart(host) || !validExportTargetPart(arch) || (host == "any") != (arch == "any") || !validHash(digest) {
		return fmt.Errorf("E_USAGE: %s", exportHiveFileUsage)
	}
	name, member, output := args[4], args[5], args[7]
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		if err != nil {
			return err
		}
		return fmt.Errorf("export output already exists: %s", output)
	}
	staged, err := stagePinnedHive(name, digest)
	if err != nil {
		return err
	}
	defer os.Remove(staged.Name())
	defer staged.Close()
	open := openBundleFile
	if standalone {
		open = openNativeSnapshot
	}
	src, err := open(staged)
	if err != nil {
		return err
	}
	if embedded {
		executable, err := os.CreateTemp("", ".bee-export-embedded-*")
		if err != nil {
			return err
		}
		defer os.Remove(executable.Name())
		defer executable.Close()
		src, err = openNestedExport(src, executable, args[1], host, arch)
		if err != nil {
			return err
		}
	}
	target, err := findFileExportTarget(src, args[1], host, arch)
	if err != nil {
		return err
	}
	files, err := src.validateFiles(target)
	if err != nil {
		return err
	}
	spec, ok := files[member]
	if !ok {
		return fmt.Errorf("file %q is not declared for %s", member, args[1])
	}
	temp, err := os.CreateTemp(filepath.Dir(output), ".bee-export-file-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	// Recover bytes as data. Do not copy executable permissions or start the target.
	if err := src.writeBlob(struct{ io.Writer }{temp}, spec); err != nil {
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Link(temp.Name(), output)
}

func findFileExportTarget(src *bundle, platform, host, arch string) (*bundleTarget, error) {
	var target *bundleTarget
	for i := range src.manifest.Targets {
		t := &src.manifest.Targets[i]
		if t.OS == host && t.Arch == arch {
			if target != nil {
				return nil, fmt.Errorf("duplicate target %s in Hive", platform)
			}
			target = t
		}
	}
	if target == nil {
		return nil, fmt.Errorf("no exact target %s in Hive", platform)
	}
	return target, nil
}

func openNestedExport(outer *bundle, executable *os.File, platform, host, arch string) (*bundle, error) {
	var inner *bundle
	if _, err := readNestedSnapshot(outer, executable, platform, host, arch, func(file *os.File) (*bundleManifest, error) {
		opened, err := openNativeSnapshot(file)
		if err != nil {
			return nil, err
		}
		inner = opened
		return &inner.manifest, nil
	}); err != nil {
		return nil, err
	}
	return inner, nil
}

func readNestedSnapshot(outer *bundle, executable *os.File, platform, host, arch string,
	inspect func(*os.File) (*bundleManifest, error),
) (*bundleManifest, error) {
	target, err := findFileExportTarget(outer, platform, host, arch)
	if err != nil {
		return nil, err
	}
	requirements := outer.manifest.ExternalRequirements
	if len(outer.manifest.Targets) > 1 {
		if err := validateExactSnapshotMembers(outer); err != nil {
			return nil, err
		}
		requirements = []string{snapshotABI(host, arch)}
	} else if len(outer.members) != 2 {
		return nil, fmt.Errorf("expected a recovered Hive with exactly one native executable")
	}

	// Verify the selected executable and its metadata; no other executable
	// or inner file needs to be expanded for a targeted inspection.
	return readSnapshotTarget(outer, executable, target, requirements, inspect)
}

// Exporting bytes does not execute the target. Accept syntactically valid
// exact target labels from the manifest, not just executable snapshot CPUs.
func validExportTargetPart(part string) bool {
	if part == "" {
		return false
	}
	for i, r := range part {
		if r >= 'a' && r <= 'z' || r >= '0' && r <= '9' || i > 0 && (r == '_' || r == '-') {
			continue
		}
		return false
	}
	return true
}
