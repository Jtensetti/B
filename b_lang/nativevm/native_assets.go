//go:build bee_native_cabi && linux && (amd64 || arm64) && cgo

package main

import (
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

const maxNativeAssets = 512
const maxNativeAssetBytes = 256 << 20

type nativeAsset struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

type nativeAssetBudget struct {
	count int
	size  int
}

// Anchor the portable path to the selected provider directory. Do not follow
// symlinks in any asset component; inspect the same leaf that will be read.
func openNativeAsset(root *os.File, path string) (*os.File, error) {
	parts := strings.Split(path, "/")
	fd := int(root.Fd())
	owned := false
	for i, part := range parts {
		flags := syscall.O_RDONLY | syscall.O_CLOEXEC | syscall.O_NOFOLLOW | syscall.O_NONBLOCK
		if i != len(parts)-1 {
			flags |= syscall.O_DIRECTORY
		}
		next, err := syscall.Openat(fd, part, flags, 0)
		if owned {
			syscall.Close(fd)
		}
		if err != nil {
			return nil, err
		}
		fd, owned = next, true
	}
	return os.NewFile(uintptr(fd), path), nil
}

func captureNativeAssets(output, directory, alias string, assets []nativeAsset, files map[string][]byte, budget *nativeAssetBudget) {
	if len(assets) == 0 {
		return
	}
	if len(assets) > maxNativeAssets-budget.count {
		fail("E_NATIVE_ASSET: too many provider assets")
	}
	root, err := os.Open(directory)
	if err != nil {
		fail("E_NATIVE_ASSET: %v", err)
	}
	defer root.Close()
	for _, spec := range assets {
		if !localBundlePath(spec.Path) || !validHash(spec.SHA256) {
			fail("E_NATIVE_ASSET: expected a local provider asset and lowercase SHA-256")
		}
		path := "native-assets/" + alias + "/" + spec.Path
		if _, exists := files[path]; exists {
			fail("E_NATIVE_ASSET: duplicate provider asset %q", spec.Path)
		}
		for other := range files {
			if strings.HasPrefix(other, path+"/") || strings.HasPrefix(path, other+"/") {
				fail("E_NATIVE_ASSET: inconsistent file and directory paths for %q", spec.Path)
			}
		}
		protectInput(filepath.Join(directory, filepath.FromSlash(spec.Path)), output)
		file, err := openNativeAsset(root, spec.Path)
		if err != nil {
			fail("E_NATIVE_ASSET: %s: %v", spec.Path, err)
		}
		limit := maxNativeAssetBytes - budget.size
		info, err := file.Stat()
		if err != nil || !info.Mode().IsRegular() || info.Size() > int64(limit) {
			file.Close()
			fail("E_NATIVE_ASSET: %s: expected a regular file within the asset size limit", spec.Path)
		}
		data, problem := io.ReadAll(io.LimitReader(file, int64(limit)+1))
		file.Close()
		if problem != nil || len(data) > limit || fmt.Sprintf("%x", sha256.Sum256(data)) != spec.SHA256 {
			fail("E_NATIVE_ASSET: %s: unreadable asset, size limit exceeded or SHA-256 mismatch", spec.Path)
		}
		files[path] = data
		budget.count++
		budget.size += len(data)
	}
}
