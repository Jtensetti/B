package main

import (
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const exportHiveFileUsage = "bvm export-hive-file [--standalone] --target OS/ARCH --expect-sha256 HEX INPUT MEMBER -o NEW"

func exportHiveFile(args []string) error {
	standalone := len(args) > 0 && args[0] == "--standalone"
	if standalone {
		args = args[1:]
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
	var target *bundleTarget
	for i := range src.manifest.Targets {
		t := &src.manifest.Targets[i]
		if t.OS == host && t.Arch == arch {
			if target != nil {
				return fmt.Errorf("duplicate target %s in Hive", args[1])
			}
			target = t
		}
	}
	if target == nil {
		return fmt.Errorf("no exact target %s in Hive", args[1])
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
