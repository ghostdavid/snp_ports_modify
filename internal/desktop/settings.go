package desktop

import (
	"fmt"
	"path/filepath"
	"runtime"

	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"
	"snp_ports_modify_go/internal/cadence"
)

type settings struct {
	cadence.Options
	threads, maxThreads, autoThreads int
}

func defaultSettings() settings {
	maximum := runtime.NumCPU()
	auto := min(maximum, runtime.GOMAXPROCS(0))
	return settings{Options: cadence.Options{Exe: cadence.DefaultExe(), AutoClose: true}, threads: auto, maxThreads: maximum, autoThreads: auto}
}

func (a *App) chooseExe() {
	s := &a.settings
	dir := ""
	if filepath.IsAbs(s.Exe) {
		dir = filepath.Dir(s.Exe)
	}
	paths, err := mygo.Dialog.Open(mygo.OpenDialogOptions{Parent: a.win, Title: "选择 Cadence 执行程序", DefaultPath: dir, Filters: []mygo.FileFilter{{Name: "应用程序", Extensions: []string{"exe"}}}})
	if err != nil {
		a.notify("无法选择执行程序", err.Error())
	} else if len(paths) == 1 {
		s.Exe = paths[0]
	}
}

func (a *App) chooseEntryDir(current string) {
	paths, err := mygo.Dialog.Open(mygo.OpenDialogOptions{Parent: a.win, Title: "选择 Python 入口文件释放目录", Directory: true, DefaultPath: current})
	if err == nil && len(paths) == 1 {
		dir := filepath.Clean(paths[0])
		if err = cadence.CheckEntryDir(dir); err == nil {
			a.settings.EntryDir = dir
		}
	}
	if err != nil {
		a.notify("无法选择入口目录", err.Error())
	}
}

func (a *App) setThreads(n int) {
	s := &a.settings
	s.threads = max(1, min(n, s.maxThreads))
	a.pool.resize(s.threads)
}

func (a *App) settingsView(c *ui.Context) {
	s := &a.settings
	ui.Scroll(c).Grow(1).FillWidth().MinHeight(0).Padding(16).Gap(12).Background(theme.Surface).Border(1, theme.Border).Radius(5).Children(func() {
		ui.Text(c, "Cadence").Bold()
		ui.Row(c).Gap(8).AlignItems(ui.Center).Children(func() {
			action(c, "选择 Cadence 执行程序", false, a.chooseExe)
			ui.TextInput(c, &s.Exe).Grow(1).MinWidth(0).Label("Cadence 程序路径").Placeholder("选择或输入 Cadence EXE 路径")
		})
		ui.Text(c, `软件自动识别本机Cadence执行程序路径，如果识别有误请手动指定。通常在安装盘符的 \Cadence\Sigrity+版本号\tools\bin 目录下`).FontSize(12).TextColor(theme.TextMuted)
		dir := s.EntryDir
		if dir == "" {
			dir, _ = cadence.DefaultEntryDir()
		}
		ui.Row(c).Gap(8).AlignItems(ui.Center).Children(func() {
			ui.Text(c, "中间 Python 入口文件释放目录").SingleLine().TextColor(theme.TextMuted)
			label, tip := dir, "选择目录"
			if dir == "" {
				label = "默认目录不可用，点击选择目录"
			} else {
				tip = cadence.EntryPath(dir)
			}
			ui.Button(c, label).Grow(1).MinWidth(0).Justify(ui.Start).Tooltip(tip).OnClick(func() { a.chooseEntryDir(dir) })
			action(c, "恢复默认目录", s.EntryDir == "", func() { s.EntryDir = "" })
		})
		ui.Text(c, "开发调试").Bold()
		ui.Row(c).Gap(16).Children(func() {
			ui.Checkbox(c, &s.ShowGUI, "显示 GUI")
			ui.Checkbox(c, &s.AutoClose, "自动关闭 GUI").Disabled(!s.ShowGUI)
		})
		ui.Text(c, "本地读取与计算").Bold()
		ui.Row(c).Gap(10).AlignItems(ui.Center).Children(func() {
			ui.Text(c, "线程数")
			n := float64(s.threads)
			ui.NumberInput(c, &n, 1, float64(s.maxThreads), 1).Label("读取与计算线程数").OnChange(func() { a.setThreads(int(n)) })
			ui.Text(c, fmt.Sprintf("自动：%d　最大：%d", s.autoThreads, s.maxThreads)).TextColor(theme.TextMuted)
			action(c, "恢复自动", s.threads == s.autoThreads, func() { a.setThreads(s.autoThreads) })
		})
		ui.Text(c, "所有设置仅在本次启动有效").TextColor(theme.TextMuted).FontSize(12)
	})
}
