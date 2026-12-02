//go:build !windows

package main

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"sync"
)

// treeStamps returns the stamp of each slash path below root. An added or
// removed entry changes its directory's stamp.
func treeStamps(root string, paths []string) ([]fileStamp, error) {
	stamps := make([]fileStamp, len(paths))
	workers := min(runtime.GOMAXPROCS(0), 8, 1+len(paths)/64)
	errs := make(chan error, workers)
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func(w int) {
			defer wg.Done()
			for i := w; i < len(paths); i += workers {
				st, err := os.Lstat(filepath.Join(root, filepath.FromSlash(paths[i])))
				if err != nil {
					errs <- err
					return
				}
				if stamps[i] = cacheStamp(st); stamps[i] == (fileStamp{}) {
					errs <- errors.New("no file identity")
					return
				}
			}
		}(w)
	}
	wg.Wait()
	select {
	case err := <-errs:
		return nil, err
	default:
		return stamps, nil
	}
}

func openedArchiveStamp(_ *os.File, info os.FileInfo) fileStamp {
	return cacheStamp(info)
}

func archiveStamp(name string) (fileStamp, int64, error) {
	info, err := os.Stat(name)
	if err != nil {
		return fileStamp{}, 0, err
	}
	stamp := cacheStamp(info)
	if stamp == (fileStamp{}) {
		return stamp, 0, errors.New("no file identity")
	}
	return stamp, info.Size(), nil
}
