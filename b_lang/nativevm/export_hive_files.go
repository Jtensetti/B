package main

import (
	"archive/zip"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strings"
)

const exportHiveFilesUsage = "bvm export-hive-files [--standalone | --embedded-native] [--with-receipt] [--tree DIR] --target OS/ARCH --expect-sha256 HEX INPUT -o NEW.zip [MEMBER...]"
const maxExportMembers = 32
const maxExportTreeMembers = 2048
const maxExportTreeBytes = 512 << 20
const recoveryReceiptName = "BEE-RECOVERY.sha256"

// Batch outputs are shared with ordinary ZIP readers; reject ambiguous,
// platform-specific paths even if the original Linux target accepts them.
func repairZIPNames(members []string) error {
	folded := make(map[string]string, len(members))
	directories := make(map[string]string)
	for _, name := range members {
		if !localBundlePath(name) || len(name) > 4096 {
			return fmt.Errorf("invalid recovery ZIP member %q", name)
		}
		for _, part := range strings.Split(name, "/") {
			if len(part) > 255 {
				return fmt.Errorf("non-portable recovery ZIP member %q", name)
			}
			for _, c := range part {
				if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || strings.ContainsRune("._@+-", c)) {
					return fmt.Errorf("non-portable recovery ZIP member %q", name)
				}
			}
			stem, _, _ := strings.Cut(strings.ToUpper(part), ".")
			switch stem {
			case "CON", "PRN", "AUX", "NUL", "COM0", "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
				"LPT0", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9":
				return fmt.Errorf("reserved recovery ZIP member %q", name)
			}
		}
		key := strings.ToLower(name)
		if _, exists := folded[key]; exists {
			return fmt.Errorf("duplicate recovery ZIP member %q", name)
		}
		folded[key] = name
		for parent := path.Dir(name); parent != "."; parent = path.Dir(parent) {
			fold := strings.ToLower(parent)
			if original, exists := directories[fold]; exists && original != parent {
				return fmt.Errorf("ambiguous recovery ZIP directories %q and %q", original, parent)
			}
			directories[fold] = parent
		}
	}
	for directory := range directories {
		if name, conflicts := folded[directory]; conflicts {
			return fmt.Errorf("recovery ZIP file used as directory: %s", name)
		}
	}
	return nil
}

func exportHiveFiles(args []string) error {
	return checkedFileExport(args, nil)
}

func checkedFileExport(args []string, check func(*bundle, *bundleTarget, map[string]bundleFile) error) error {
	standalone, embedded := false, false
	if len(args) > 0 {
		standalone = args[0] == "--standalone"
		embedded = args[0] == "--embedded-native"
		if standalone || embedded {
			args = args[1:]
		}
	}
	withReceipt := len(args) > 0 && args[0] == "--with-receipt"
	if withReceipt {
		args = args[1:]
	}
	var tree string
	if len(args) >= 2 && args[0] == "--tree" {
		tree, args = args[1], args[2:]
		if err := repairZIPNames([]string{tree}); err != nil {
			return err
		}
	}
	if len(args) < 7 || (tree == "" && (len(args) == 7 || len(args) > 7+maxExportMembers)) ||
		(tree != "" && len(args) != 7) || args[0] != "--target" ||
		args[2] != "--expect-sha256" || args[5] != "-o" || (!standalone && !bundlePath(args[4])) ||
		!strings.EqualFold(filepath.Ext(args[6]), ".zip") {
		return fmt.Errorf("E_USAGE: %s", exportHiveFilesUsage)
	}
	host, arch, ok := strings.Cut(args[1], "/")
	digest := strings.ToLower(args[3])
	if !ok || !validExportTargetPart(host) || !validExportTargetPart(arch) || (host == "any") != (arch == "any") || !validHash(digest) {
		return fmt.Errorf("E_USAGE: %s", exportHiveFilesUsage)
	}
	output := args[6]
	members := append([]string(nil), args[7:]...)
	if err := validateRecoveryZIPNames(members, withReceipt); err != nil {
		return err
	}
	if _, err := os.Lstat(output); !os.IsNotExist(err) {
		if err != nil {
			return err
		}
		return fmt.Errorf("export output already exists: %s", output)
	}
	input, err := stagePinnedHive(args[4], digest)
	if err != nil {
		return err
	}
	defer os.Remove(input.Name())
	defer input.Close()
	open := openBundleFile
	if standalone {
		open = openNativeSnapshot
	}
	archive, err := open(input)
	if err != nil {
		return err
	}
	if embedded {
		executable, err := os.CreateTemp("", ".bee-export-set-embedded-*")
		if err != nil {
			return err
		}
		defer os.Remove(executable.Name())
		defer executable.Close()
		archive, err = openNestedExport(archive, executable, args[1], host, arch)
		if err != nil {
			return err
		}
	}
	target, err := findFileExportTarget(archive, args[1], host, arch)
	if err != nil {
		return err
	}
	files, err := archive.validateFiles(target)
	if err != nil {
		return err
	}
	if tree != "" {
		members, err = recoveryTreeMembers(tree, files)
		if err != nil {
			return err
		}
		if err := validateRecoveryZIPNames(members, withReceipt); err != nil {
			return err
		}
	}
	if check != nil {
		if err := check(archive, target, files); err != nil {
			return err
		}
	}
	sort.Strings(members)
	for _, name := range members {
		if _, ok := files[name]; !ok {
			return fmt.Errorf("file %q is not declared for %s", name, args[1])
		}
	}
	temp, err := os.CreateTemp(filepath.Dir(output), ".bee-export-set-*")
	if err != nil {
		return err
	}
	defer os.Remove(temp.Name())
	defer temp.Close()
	zipOut := zip.NewWriter(temp)
	for _, name := range members {
		spec := files[name]
		header := &zip.FileHeader{Name: name, Method: zip.Store}
		mode := os.FileMode(0444)
		if spec.Executable {
			mode |= 0111
		}
		header.SetMode(mode)
		member, err := zipOut.CreateHeader(header)
		if err != nil {
			return err
		}
		if err := archive.writeBlob(member, spec); err != nil {
			return err
		}
	}
	if withReceipt {
		format := "hive"
		if standalone {
			format = "standalone"
		} else if embedded {
			format = "embedded-native"
		}
		if err := writeRecoveryReceipt(zipOut, format, digest, args[1], members, files); err != nil {
			return err
		}
	}
	if err := zipOut.Close(); err != nil {
		return err
	}
	if err := temp.Close(); err != nil {
		return err
	}
	return os.Link(temp.Name(), output)
}

func validateRecoveryZIPNames(members []string, withReceipt bool) error {
	if withReceipt {
		members = append(append([]string(nil), members...), recoveryReceiptName)
	}
	return repairZIPNames(members)
}

func recoveryTreeMembers(tree string, files map[string]bundleFile) ([]string, error) {
	prefix := tree + "/"
	var members []string
	var size int64
	for name, file := range files {
		if !strings.HasPrefix(name, prefix) {
			continue
		}
		if len(members) >= maxExportTreeMembers || file.Size < 0 || file.Size > maxExportTreeBytes-size {
			return nil, fmt.Errorf("recovery tree exceeds %d members or %d bytes", maxExportTreeMembers, maxExportTreeBytes)
		}
		size += file.Size
		members = append(members, name)
	}
	if len(members) == 0 {
		return nil, fmt.Errorf("no declared files beneath %q", tree)
	}
	return members, nil
}

func writeRecoveryReceipt(out *zip.Writer, format, digest, target string, members []string, files map[string]bundleFile) error {
	header := &zip.FileHeader{Name: recoveryReceiptName, Method: zip.Store}
	header.SetMode(0444)
	entry, err := out.CreateHeader(header)
	if err != nil {
		return err
	}
	var text strings.Builder
	fmt.Fprintf(&text, "# Bee recovery v1\n# Source format: %s\n# Source SHA-256: %s\n# Target: %s\n", format, digest, target)
	for _, name := range members {
		fmt.Fprintf(&text, "%s  %s\n", files[name].SHA256, name)
	}
	_, err = entry.Write([]byte(text.String()))
	return err
}
