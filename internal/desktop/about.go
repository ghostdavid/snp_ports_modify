package desktop

import (
	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"
)

const aboutTitle = "关于"

func (a *App) showAbout() {
	heading := mygo.App.Name() + " v" + mygo.App.Version()
	var win *mygo.Window
	closeWindow := func() { win.Close() }
	firstView := true
	win = mygo.NewWindow(mygo.WindowOptions{
		Title: aboutTitle, Parent: a.win, Modal: true, SkipTaskbar: true,
		Width: 740, Height: 540, MinWidth: 420, MinHeight: 260,
		Content: ui.View(func(c *ui.Context) {
			c.SetTheme(theme)
			c.OnWindowShortcut(0, ui.KeyEscape, closeWindow)
			ui.Column(c).Fill().Padding(16).Gap(12).Children(func() {
				ui.Text(c, heading).Bold().SingleLine()
				text := ui.TextArea(c, &a.licenses).Label("许可证").ReadOnly(true).
					FillWidth().Grow(1).MinHeight(0).KeepScrollbars(true)
				if firstView {
					text.SetTextSelection(0, 0)
					firstView = false
				}
				ui.Button(c, "关闭").AlignSelf(ui.End).AutoFocus().OnClick(closeWindow)
			})
		}),
	})
}
