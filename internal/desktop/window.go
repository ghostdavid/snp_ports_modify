package desktop

import (
	"fmt"
	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"
	"golang.org/x/sys/windows"
	"snp_ports_modify_go/internal/cadence"
	"time"
)

func Run(author, licenses string, icon []byte) error {
	h, exists, e := cadence.Instance()
	if e != nil {
		return e
	}
	if exists {
		return nil
	}
	defer windows.CloseHandle(h)
	a := New(author, licenses)
	mygo.App.WhenReady(func() {
		if active, e := cadence.WriterActive(); active || e != nil {
			msg := "上一次 Cadence 任务仍可能写入文件。请等对应进程结束后再打开本程序。"
			if e != nil {
				msg = fmt.Sprintf("无法确认 Cadence 状态：%s", e)
			}
			mygo.Dialog.Error(Title, msg)
			mygo.App.Quit()
			return
		}
		a.win = mygo.NewWindow(mygo.WindowOptions{Title: Title, Content: ui.View(a.View), Width: 1060, Height: 740, MinWidth: 850, MinHeight: 490})
		if len(icon) > 0 {
			_ = a.win.SetIcon(icon)
		}
		a.win.OnClose(func(event *mygo.CloseEvent) {
			if a.closing {
				return
			}
			external := false
			for _, p := range a.pages {
				if p.busy && p.stop == nil {
					event.PreventDefault()
					a.notify("任务进行中", "请等待本地文件任务完成再关闭窗口。")
					return
				}
				external = external || p.stop != nil
			}
			if external && !a.confirm("停止等待并关闭？", "关闭不会终止 Cadence；外部任务可能仍在写入，请勿修改相关文件。", "停止等待并关闭") {
				event.PreventDefault()
				return
			}
			a.closing = true
			for _, p := range a.pages {
				if p.stop != nil {
					p.stop()
				}
			}
		})
		done := make(chan struct{})
		a.win.OnClosed(func() { close(done) })
		go func() {
			t := time.NewTicker(150 * time.Millisecond)
			defer t.Stop()
			for {
				select {
				case <-done:
					return
				case <-t.C:
					if v, _ := windows.WaitForSingleObject(h, 0); v == windows.WAIT_OBJECT_0 {
						a.win.Show()
						a.win.Focus()
					}
				}
			}
		}()
	})
	return mygo.App.Run()
}
