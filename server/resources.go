package main

import (
	"os"
	"sync"
)

// Bound disk consumption even for a noisy long-running child.
type rolling struct {
	mu   sync.Mutex
	path string
	file *os.File
	size int64
}

func (l *rolling) Write(p []byte) (int, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.file != nil && l.size >= 1024*1024 {
		if err := l.file.Close(); err != nil {
			return 0, err
		}
		l.file = nil
		if err := os.Rename(l.path, l.path+".old"); err != nil {
			return 0, err
		}
	}
	if l.file == nil {
		f, err := os.OpenFile(l.path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			return 0, err
		}
		info, err := f.Stat()
		if err != nil {
			f.Close()
			return 0, err
		}
		l.file = f
		l.size = info.Size()
	}
	n, err := l.file.Write(p)
	l.size += int64(n)
	return n, err
}
func (l *rolling) close() {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.file != nil {
		l.file.Close()
		l.file = nil
	}
}
