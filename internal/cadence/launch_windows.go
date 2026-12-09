package cadence

import (
	"context"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	_ "embed"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"golang.org/x/sys/windows"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"snp_ports_modify_go/internal/jobs"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

//go:embed bridge.py
var bridge []byte

const guardName = `Local\SparaPortcutCadence.Executing.v1`
const instanceName = `Local\SparaPortcutCadence.OpenMain.v1`

func WriterActive() (bool, error) {
	n, _ := windows.UTF16PtrFromString(guardName)
	h, e := windows.OpenEvent(windows.SYNCHRONIZE, false, n)
	if errors.Is(e, windows.ERROR_FILE_NOT_FOUND) {
		return false, nil
	}
	if e != nil {
		return true, e
	}
	windows.CloseHandle(h)
	return true, nil
}
func Instance() (windows.Handle, bool, error) {
	n, _ := windows.UTF16PtrFromString(instanceName)
	h, e := windows.CreateEvent(nil, 0, 0, n)
	if errors.Is(e, windows.ERROR_ALREADY_EXISTS) {
		if h != 0 {
			e = windows.SetEvent(h)
			windows.CloseHandle(h)
		}
		return 0, true, e
	}
	return h, false, e
}
func DefaultExe() string {
	v := strings.Trim(strings.TrimSpace(os.Getenv("SIGRITY_EDA_DIR")), `"`)
	if v != "" {
		p := filepath.Join(v, "tools", "bin", "Clarity3DLayout.exe")
		if ValidExe(p) == nil {
			return p
		}
	}
	return ""
}
func ValidExe(path string) error {
	if filepath.IsAbs(path) && strings.EqualFold(filepath.Ext(path), ".exe") {
		if s, e := os.Stat(path); e == nil && s.Mode().IsRegular() {
			return nil
		}
	}
	return errors.New("请选择有效的 Cadence EXE 绝对路径")
}
func mac(key []byte, parts ...[]byte) []byte {
	m := hmac.New(sha256.New, key)
	for _, p := range parts {
		m.Write(p)
	}
	return m.Sum(nil)
}
func receive(c net.Conn, n int) ([]byte, error) {
	v := make([]byte, n)
	_, e := io.ReadFull(c, v)
	return v, e
}
func expect(c net.Conn, b byte) error {
	v, e := receive(c, 1)
	if e != nil {
		return e
	}
	if v[0] != b {
		return errors.New("无效的 Cadence 接收回报")
	}
	return nil
}

type Options struct {
	Exe, EntryDir      string
	ShowGUI, AutoClose bool
}

type Task struct {
	options  Options
	data     []byte
	closeGUI bool
}

func (o Options) Prepare(p jobs.Plan) (Task, error) {
	o.Exe = strings.Trim(strings.TrimSpace(o.Exe), `"`)
	if e := ValidExe(o.Exe); e != nil {
		return Task{}, e
	}
	p.Close = o.ShowGUI && o.AutoClose
	data, e := p.ASCII()
	if e != nil || len(data) > 64<<20 {
		return Task{}, errors.New("任务过大或无法编码")
	}
	return Task{o, data, p.Close}, nil
}

func (task Task) Run(ctx context.Context, log func(string)) error {
	exe, gui, data := task.options.Exe, task.options.ShowGUI, task.data
	var key [32]byte
	if _, e := rand.Read(key[:]); e != nil {
		return e
	}
	l, e := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if e != nil {
		return e
	}
	defer l.Close()
	file, e := entry(task.options.EntryDir)
	if e != nil {
		return fmt.Errorf("无法准备 Cadence 固定入口：%w", e)
	}
	defer file.Close()
	args := []string{"-py", filepath.ToSlash(file.Name())}
	if !gui {
		args = append([]string{"-NoUI"}, args...)
	}
	cmd := exec.Command(exe, args...)
	cmd.Env = append(os.Environ(), "PORTCUT_GO_KEY="+hex.EncodeToString(key[:]), "PORTCUT_GO_PORT="+strconv.Itoa(l.Addr().(*net.TCPAddr).Port))
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: !gui}
	if e = cmd.Start(); e != nil {
		return e
	}
	log(fmt.Sprintf("已启动 Cadence（PID %d），等待接收任务", cmd.Process.Pid))
	exited := make(chan struct{})
	var waitErr error
	go func() { waitErr = cmd.Wait(); close(exited) }()
	defer context.AfterFunc(ctx, func() { l.Close() })()
	deadline := time.Now().Add(120 * time.Second)
	for time.Now().Before(deadline) {
		if e = ctx.Err(); e != nil {
			return e
		}
		l.SetDeadline(time.Now().Add(time.Second))
		c, e := l.Accept()
		if ne, ok := e.(net.Error); ok && ne.Timeout() {
			select {
			case <-exited:
				return fmt.Errorf("连接前进程退出：%v", waitErr)
			default:
			}
			continue
		}
		if e != nil {
			return e
		}
		c.SetDeadline(time.Now().Add(5 * time.Second))
		auth, e := receive(c, 64)
		if e != nil || !hmac.Equal(auth[32:], mac(key[:], []byte("client"), auth[:32])) {
			c.Close()
			continue
		}
		defer c.Close()
		stop := context.AfterFunc(ctx, func() { c.Close() })
		defer stop()
		c.SetDeadline(time.Now().Add(time.Minute))
		worker := binary.BigEndian.AppendUint32(nil, uint32(len(bridge)))
		worker = append(worker, bridge...)
		worker = append(worker, mac(key[:], []byte("worker"), auth[:32], bridge)...)
		if _, e = c.Write(worker); e != nil {
			return e
		}
		size := binary.BigEndian.AppendUint64(nil, uint64(len(data)))
		if _, e = c.Write(append(size, mac(key[:], []byte("size"), auth[:32], size)...)); e != nil {
			return e
		}
		if e = expect(c, 'G'); e != nil {
			return e
		}
		if e = ctx.Err(); e != nil {
			return e
		}
		var once sync.Once
		guardWait := func() {
			once.Do(func() {
				log("未确认外部写入结束，正在检查执行端保护。")
				for ctx.Err() == nil {
					active, e := WriterActive()
					if !active && e == nil {
						break
					}
					select {
					case <-ctx.Done():
						return
					case <-time.After(time.Second):
					}
				}
			})
		}
		e = func() error {
			if _, e := c.Write(data); e != nil {
				return e
			}
			if _, e := c.Write(mac(key[:], auth[:32], data)); e != nil {
				return e
			}
			if e := expect(c, 'R'); e != nil {
				return e
			}
			log("Cadence 已接收任务，正在执行")
			c.SetDeadline(time.Time{})
			closing := false
			for {
				b, e := receive(c, 1)
				if e != nil {
					if !closing {
						return e
					}
					if active, er := WriterActive(); active || er != nil {
						return errors.New("未确认 Cadence 执行端退出")
					}
					b = []byte{'D'}
				}
				switch b[0] {
				case 'P', 'E':
					length, e := receive(c, 4)
					if e != nil {
						return e
					}
					n := binary.BigEndian.Uint32(length)
					if n > 32768 {
						return errors.New("回报过长")
					}
					msg, e := receive(c, int(n))
					if e != nil {
						return e
					}
					if b[0] == 'E' {
						return errors.New(string(msg))
					}
					log(string(msg))
				case 'X':
					closing = true
					c.SetReadDeadline(time.Now().Add(30 * time.Second))
					log("任务指令已执行，等待 Cadence 自动退出")
				case 'D':
					if task.closeGUI && !closing {
						return errors.New("未收到自动关闭确认")
					}
					if closing {
						select {
						case <-exited:
							if waitErr != nil {
								return fmt.Errorf("任务完成但进程异常退出：%w", waitErr)
							}
							log("任务完成，Cadence 进程已退出")
						case <-time.After(30 * time.Second):
							return errors.New("任务完成，未确认进程自动退出")
						case <-ctx.Done():
							return ctx.Err()
						}
					} else {
						log("任务完成，请核对结果文件")
					}
					return nil
				default:
					return errors.New("未知 Cadence 回报")
				}
			}
		}()
		if e != nil && ctx.Err() == nil {
			log("Cadence 执行失败：" + e.Error())
			guardWait()
		}
		return e
	}
	return errors.New("等待连接超时，请核对许可证和 -py 支持情况")
}
