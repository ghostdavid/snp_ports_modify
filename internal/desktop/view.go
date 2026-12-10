package desktop

import (
	"fmt"
	"github.com/egoist/mygo/ui"
	"path/filepath"
	"slices"
	"snp_ports_modify_go/internal/jobs"
	ts "snp_ports_modify_go/internal/touchstone"
)

var theme = func() *ui.Theme {
	t := *ui.LightTheme()
	t.Font = "Microsoft YaHei UI"
	t.FontSize = 14
	t.Accent = ui.Hex("#14647a")
	t.Focus = t.Accent
	t.Background = ui.Hex("#f2f5f6")
	t.Text = ui.Hex("#192f37")
	t.Border = ui.Hex("#c4d1d5")
	t.ScrollbarStyle = ui.ScrollbarStyle{TrackWidth: 10, ThumbWidth: 7, Track: ui.Hex("#dce4e6"), Thumb: ui.Hex("#82989e"), Square: true}
	return &t
}()

func (a *App) View(c *ui.Context) {
	c.SetTheme(theme)
	ui.Column(c).Fill().Padding(12).Gap(8).Children(func() {
		tabs := ui.TabsBase(c, &a.tab, len(workTabs)+1)
		tabs.List.FillWidth().PaddingX(8).Gap(4).Children(func() {
			for i, label := range workTabs {
				a.tabLabel(c, tabs, i, label)
			}
			ui.Box(c).Grow(1)
			a.tabLabel(c, tabs, len(workTabs), "设置")
		})
		ui.Divider(c).Background(ui.Hex("#91aab3"))
		if a.tab == len(workTabs) {
			a.settingsView(c.Key("settings"))
		} else {
			p := a.pages[a.tab]
			pageSurface(ui.Column(c.Key(a.tab)), workTabs[a.tab]).Padding(6, 8).Gap(7).Children(func() {
				a.toolbar(c, p)
				if d := p.current(); d != nil && p.id == 0 {
					ui.Text(c, d.preview.Note).FontSize(12).TextColor(ui.Hex("#744916")).MaxHeight(90)
				}
				ui.SplitVerticalPercent(c, &p.height, func() { a.content(c, p) }, func() { a.journal(c, p) }).Grow(1).FillWidth().SplitLimits(ui.SplitLimits{FirstMin: 75, SecondMin: 60}).SplitReset(70)
			})
		}
		ui.Button(c, a.aboutLabel).AlignSelf(ui.End).Padding(4, 12).Tooltip(aboutTitle).OnClick(a.showAbout)
	})
}

func pageSurface(root ui.Element, title string) ui.Element {
	return root.Role(ui.RoleTabPanel).Label(title).Grow(1).MinHeight(0).FillWidth().
		Background(theme.Surface).Radius(5)
}

func action(c *ui.Context, title string, disabled bool, fn func()) {
	ui.Button(c, title).Disabled(disabled).OnClick(fn)
}
func (a *App) tabLabel(c *ui.Context, tabs ui.TabsParts, i int, label string) {
	tab := tabs.Tab(i).Label(label).Padding(8, 12).Radius(theme.Radius)
	switch {
	case i == a.tab:
		tab.Background(theme.Accent).Border(1, theme.Accent).TextColor(theme.AccentText).FontWeight(600)
	case tab.Hovered():
		tab.Background(theme.SurfaceHover).Border(1, theme.Accent).TextColor(theme.Text)
	default:
		tab.Background(ui.Hex("#e4ecef")).Border(1, ui.Hex("#788e96")).TextColor(theme.Text)
	}
	tab.Children(func() { ui.Text(c, label).SingleLine() })
}
func (a *App) toolbar(c *ui.Context, p *page) {
	ui.Row(c).Justify(ui.Start).Gap(8).AlignItems(ui.Center).Children(func() {
		action(c, loadSParams, p.busy, func() { a.chooseFiles(p) })
		switch p.id {
		case 0, 3:
			sel := ui.Select(c, &p.choice, p.choices).Grow(1).MinWidth(60).Label("当前文件").Disabled(len(p.choices) == 0 || p.busy)
			if sel.Changed() {
				p.selected = slices.Index(p.choices, p.choice)
				p.resetLists()
			}
		case 1:
			action(c, "加载 CSV", p.busy, func() { a.openCSV(p) })
			action(c, "保存检索关键词", p.busy, func() { a.saveCSV(p) })
			ui.Column(c).Grow(1).MinWidth(0).Gap(2).Children(func() {
				ui.Text(c, "1、同一行命中的端口裁切到同一份 S 参数文件，不同行分别生成独立文件。").FontSize(12).TextColor(theme.TextMuted)
				ui.Text(c, "2、关键词默认匹配全名；包含匹配请在前后加通配符 *，如 *TX*。").FontSize(12).TextColor(theme.TextMuted)
			})
		case 2:
			if d := p.current(); d != nil {
				ui.Text(c, filepath.Base(d.path)).MaxLines(1)
			}
		}
	})
	if p.id == 0 {
		ui.Row(c).Justify(ui.Start).Gap(16).AlignItems(ui.Center).Children(func() {
			ui.PrimaryButton(c, "开始转换").Disabled(p.busy || !p.hasWork()).OnClick(func() { a.convert(p) })
			if ui.Checkbox(c, &p.verify, "核验首频点（只读）").Disabled(p.busy || len(p.docs) != 1).Changed() {
				a.load(p, p.paths(), true)
			}
			if ui.Checkbox(c, &p.clean, "清理数据段无用注释").Disabled(p.busy).Changed() && len(p.docs) > 0 {
				a.load(p, p.paths(), true)
			}
		})
		return
	}
	ui.Row(c).Justify(ui.Start).Gap(8).AlignItems(ui.Center).Children(func() {
		run := [...]string{"开始运行", "裁切", "开始调整"}[p.id-1]
		ui.PrimaryButton(c, run).Disabled(p.busy || !p.hasWork()).OnClick(func() { a.run(p) })
		if p.id == 1 || p.id == 2 {
			hit, miss := "命中端口", "未命中端口"
			if p.id == 2 {
				hit, miss = "选中端口", "未选中端口"
			}
			ui.Text(c, hit)
			ui.Select(c, &p.hit, jobs.States).Width(108).Label(hit + "属性").Disabled(p.busy)
			ui.Text(c, miss)
			ui.Select(c, &p.miss, jobs.States).Width(108).Label(miss + "属性").Disabled(p.busy)
		} else {
			ui.Text(c, "排序优先")
			if ui.Select(c, &p.priority, []string{"器件名", "网络名"}).Width(96).Disabled(p.busy).Changed() {
				a.sort(p)
			}
			ui.Text(c, "器件字段")
			if ui.TextInput(c, &p.fields).Width(144).Label("器件字段").Disabled(p.busy).Submitted() {
				a.sort(p)
			}
			action(c, "应用", p.busy, func() { a.sort(p) })
		}
	})
}
func pane(c *ui.Context, title string, header, body func()) {
	ui.Column(c).Fill().Padding(8).Gap(6).Clip().Children(func() {
		ui.Row(c).AlignItems(ui.Center).Gap(5).Children(func() {
			ui.Text(c, title).Bold().MaxLines(1).Grow(1)
			if header != nil {
				header()
			}
		})
		body()
	})
}
func listPane(c *ui.Context, content func() ui.Element) {
	scrollPane(c, content).Border(1, theme.Border)
}
func scrollPane(c *ui.Context, content func() ui.Element) ui.Element {
	frame := ui.Column(c).Grow(1).MinHeight(0).MinWidth(0).FillWidth().Clip()
	pos := ui.Local(frame, "scroll", func() ui.ScrollState { return ui.ScrollState{} })
	return frame.Children(func() {
		content().Grow(1).MinHeight(0).FillWidth().KeepScrollbars(true).TrackScroll(pos)
		// MyGo supplies the draggable tracks for overflowing axes. Keep the idle tracks visible too.
		ui.Box(c).Absolute().Top(0).Bottom(0).Left(0).Right(0).IgnoreInput(true).Draw(func(p *ui.Painter, r ui.Rect) {
			st := theme.ScrollbarStyle
			if pos.MaxX == 0 {
				p.Fill(ui.Rect{X: r.X, Y: r.Y + r.H - st.TrackWidth, W: r.W, H: st.TrackWidth}, st.Track, 0)
			}
			if pos.MaxY == 0 {
				p.Fill(ui.Rect{X: r.X + r.W - st.TrackWidth, Y: r.Y, W: st.TrackWidth, H: r.H}, st.Track, 0)
			}
		})
	})
}
func area(c *ui.Context, key any, text *string, label string, read bool) {
	scrollPane(c.Key(key), func() ui.Element { return ui.TextArea(c, text).Label(label).ReadOnly(read).NoWrap() })
}
func (a *App) content(c *ui.Context, p *page) {
	d := p.current()
	if p.id == 2 {
		pane(c, "端口注释", func() {
			ui.Text(c, fmt.Sprintf("已选 %d 行 · Ctrl 多选 / Shift 连选", p.chosen.Len())).TextColor(theme.TextMuted).FontSize(12)
		}, func() { freePorts(c, p, d) })
		return
	}
	ui.SplitPercent(c, &p.left, func() {
		switch p.id {
		case 0:
			pane(c, "原始注释（只读）", nil, func() {
				v := ""
				if d != nil {
					v = d.preview.Original
				}
				area(c, d, &v, "原始注释", true)
			})
		case 1:
			pane(c, "检索关键词", func() { ui.Checkbox(c, &p.matchCase, "区分大小写").Disabled(p.busy) }, func() {
				scrollPane(c, func() ui.Element {
					return ui.TextArea(c, &p.keywords).NoWrap().Label("检索关键词").ReadOnly(p.busy).Placeholder("每行一组，例如 *TX*,*RX*")
				})
				if p.csv != "" {
					ui.Text(c, p.csv).MaxLines(1).FontSize(11)
				}
			})
		case 3:
			pane(c, "原始端口顺序", nil, func() { a.portList(c, p, d, false) })
		}
	}, func() {
		switch p.id {
		case 0:
			editable := d != nil && d.preview.Mode == ts.Convert
			caption := "处理结果（只读）"
			if editable {
				caption = "Cadence 主表（可编辑）"
			}
			pane(c, caption, nil, func() {
				v := ""
				draft := &v
				if d != nil {
					draft = &d.draft
				}
				area(c, d, draft, "处理结果", p.busy || !editable)
			})
		case 1:
			pane(c, "已选 S 参数文件", func() { ui.Text(c, fmt.Sprintf("%d 个", len(p.docs))).FontSize(12) }, func() {
				var w float32
				for _, v := range p.docs {
					w = max(w, lineWidth(filepath.Base(v.path)))
				}
				listPane(c, func() ui.Element {
					return ui.List(c, &p.right, len(p.docs), func(i int) { ui.Text(c, filepath.Base(p.docs[i].path)).NoWrap().Padding(4, 6).Tooltip(p.docs[i].path) }).RowWidth(w)
				})
			})
		case 3:
			pane(c, "调整后端口顺序（可拖动）", nil, func() { a.portList(c, p, d, true) })
		}
	}).Fill().SplitLimits(ui.SplitLimits{FirstMin: 110, SecondMin: 110}).SplitReset(50)
}
func (a *App) portList(c *ui.Context, p *page, d *document, right bool) {
	state := &p.rows
	if right {
		state = &p.right
	}
	n := 0
	var w float32
	if d != nil {
		n = len(d.scan.Names)
		w = d.width
	}
	name := func(i int) string {
		row := i
		if right {
			row = d.order[i]
		}
		return d.scan.Names[row]
	}
	state.Label = name
	if right && d != nil && !p.busy {
		state.Reorder = func(rows []int, to int) { d.order = moveRows(d.order, rows, to) }
	} else {
		state.Reorder = nil
	}
	listPane(c.Key(d), func() ui.Element {
		return ui.List(c, state, n, func(i int) { ui.Text(c, name(i)).NoWrap().Padding(4, 6) }).RowWidth(w).Disabled(p.busy)
	})
}
func (a *App) journal(c *ui.Context, p *page) {
	ui.Column(c).Fill().Gap(4).Padding(6).Background(ui.Hex("#000000")).Radius(5).Children(func() {
		ui.Text(c, "状态日志").TextColor(ui.Hex("#9bbcc2")).FontSize(12).Bold()
		listPane(c, func() ui.Element {
			return ui.List(c, &p.logList, len(p.logs), func(i int) { ui.Text(c, p.logs[i]).NoWrap().Padding(1, 5).FontSize(13).TextColor(ui.Hex("#e3eff1")) }).RowWidth(p.logWidth).PaddingBottom(theme.ScrollbarStyle.TrackWidth).PaddingRight(theme.ScrollbarStyle.TrackWidth)
		})
	})
}
