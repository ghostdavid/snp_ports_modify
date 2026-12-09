package main

import (
	"embed"
	"fmt"
	"io"
	"io/fs"
)

//go:embed LICENSE third_party/*.txt
var notices embed.FS

func writeLicenses(w io.Writer) error {
	return fs.WalkDir(notices, ".", func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		b, err := notices.ReadFile(path)
		if err != nil {
			return err
		}
		_, err = fmt.Fprintf(w, "===== %s =====\n%s\n", path, b)
		return err
	})
}
