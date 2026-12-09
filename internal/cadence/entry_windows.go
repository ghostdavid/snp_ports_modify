package cadence

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"golang.org/x/sys/windows"
	"snp_ports_modify_go/internal/files"
)

//go:embed bootstrap.py
var bootstrapTemplate []byte

var bootstrap, bootstrapErr = makeBootstrap()

func makeBootstrap() ([]byte, error) {
	token := []byte("@WORKER_SHA256@")
	nonASCII := func(r rune) bool { return r > 127 }
	if len(bridge) == 0 || len(bridge) > 256<<10 || bytes.Count(bootstrapTemplate, token) != 1 || bytes.IndexFunc(bootstrapTemplate, nonASCII) >= 0 || bytes.IndexFunc(bridge, nonASCII) >= 0 {
		return nil, errors.New("EXE 内嵌的 Cadence 入口或业务脚本格式无效")
	}
	return bytes.Replace(bootstrapTemplate, token, fmt.Appendf(nil, "%x", sha256.Sum256(bridge)), 1), nil
}

func DefaultEntryDir() (string, error) {
	root, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	if !filepath.IsAbs(root) {
		return "", errors.New("用户缓存路径不是绝对路径")
	}
	return filepath.Join(root, "snp_ports_modify_go", "cadence"), nil
}

func checkDir(dir, createFrom string) error {
	if !filepath.IsAbs(dir) || filepath.Clean(dir) != dir {
		return fmt.Errorf("请选择有效的入口文件绝对目录：%s", dir)
	}
	if parent := filepath.Dir(dir); parent != dir {
		if err := checkDir(parent, createFrom); err != nil {
			return err
		}
	}
	u, err := windows.UTF16PtrFromString(dir)
	if err != nil {
		return err
	}
	a, err := windows.GetFileAttributes(u)
	if errors.Is(err, windows.ERROR_FILE_NOT_FOUND) && createFrom != "" && (dir == createFrom || filepath.Dir(dir) == createFrom) {
		if err := os.Mkdir(dir, 0700); err != nil && !os.IsExist(err) {
			return err
		}
		a, err = windows.GetFileAttributes(u)
	}
	if err != nil {
		return fmt.Errorf("%s: %w", dir, err)
	}
	if a&windows.FILE_ATTRIBUTE_DIRECTORY == 0 || a&windows.FILE_ATTRIBUTE_REPARSE_POINT != 0 {
		return fmt.Errorf("入口路径包含非普通目录或链接：%s", dir)
	}
	return nil
}

func CheckEntryDir(dir string) error { return checkDir(dir, "") }

var entryName = fmt.Sprintf("bootstrap-%x.py", sha256.Sum256(bootstrap))

func EntryPath(dir string) string { return filepath.Join(dir, entryName) }

// Keep a read-only, non-delete-sharing handle while Cadence opens the verified path.
func openEntry(path string) (*os.File, error) {
	p, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return nil, err
	}
	h, err := windows.CreateFile(p, windows.GENERIC_READ, windows.FILE_SHARE_READ, nil, windows.OPEN_EXISTING, windows.FILE_FLAG_OPEN_REPARSE_POINT, 0)
	if err != nil {
		return nil, &os.PathError{Op: "open", Path: path, Err: err}
	}
	f := os.NewFile(uintptr(h), path)
	var info windows.ByHandleFileInformation
	err = windows.GetFileInformationByHandle(h, &info)
	if err == nil && (info.FileAttributes&(windows.FILE_ATTRIBUTE_DIRECTORY|windows.FILE_ATTRIBUTE_REPARSE_POINT) != 0 || info.NumberOfLinks != 1 || info.FileIndexHigh|info.FileIndexLow == 0) {
		err = fmt.Errorf("缓存入口不是唯一的普通文件：%s", path)
	}
	if err == nil {
		var b []byte
		b, err = io.ReadAll(io.LimitReader(f, int64(len(bootstrap))+1))
		if err == nil && !bytes.Equal(b, bootstrap) {
			err = fmt.Errorf("缓存入口与 EXE 不一致，未执行；请关闭使用它的程序，移走此文件后重试：%s", path)
		}
	}
	if err != nil {
		f.Close()
		return nil, err
	}
	return f, nil
}

func entry(dir string) (*os.File, error) {
	if bootstrapErr != nil {
		return nil, bootstrapErr
	}
	var createFrom string
	if dir == "" {
		var err error
		dir, err = DefaultEntryDir()
		if err != nil {
			return nil, err
		}
		createFrom = filepath.Dir(dir)
	}
	if err := checkDir(dir, createFrom); err != nil {
		return nil, err
	}
	path := EntryPath(dir)
	if f, err := openEntry(path); !os.IsNotExist(err) {
		return f, err
	}
	stage, err := os.CreateTemp(dir, ".install-*")
	if err != nil {
		return nil, err
	}
	defer os.Remove(stage.Name())
	_, err = stage.Write(bootstrap)
	if err == nil {
		err = stage.Sync()
	}
	if closeErr := stage.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return nil, err
	}
	if err := files.Move(stage.Name(), path, false); err != nil && !os.IsExist(err) {
		return nil, err
	}
	return openEntry(path)
}
