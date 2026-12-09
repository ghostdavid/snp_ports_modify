package desktop

import "github.com/egoist/mygo/ui"

func (p *page) choosePort(i int, mods ui.Modifiers) {
	if mods&ui.Shift != 0 && p.anchor >= 0 {
		if mods&ui.Ctrl == 0 {
			p.chosen.Clear()
		}
		for j := min(i, p.anchor); j <= max(i, p.anchor); j++ {
			p.chosen.Add(j)
		}
	} else {
		p.anchor = i
		switch {
		case mods&ui.Ctrl == 0:
			p.chosen.Clear()
			p.chosen.Add(i)
		case p.chosen.Has(i):
			p.chosen.Remove(i)
		default:
			p.chosen.Add(i)
		}
	}
	p.cursor = i
}

func freePorts(c *ui.Context, p *page, d *document) {
	scrollPane(c.Key(d), func() ui.Element {
		track := theme.ScrollbarStyle.TrackWidth
		list := ui.ScrollHorizontal(c).Column().Wrap().AlignContent(ui.Start).AlignItems(ui.Stretch).GapX(10).Padding(0, track, track, 0).
			Role(ui.RoleList).Label("端口注释列表").Multiselectable(true).Focusable().Disabled(p.busy)
		if d == nil || len(d.portLabels) == 0 {
			return list
		}
		_, lineHeight := c.MeasureText(0, ui.Span{Text: "端口 Ag"})
		height := lineHeight + 6
		n := len(d.portLabels)
		rows := max(1, int((list.LayoutBounds().H-track)/height))
		show := -1
		for _, mods := range []ui.Modifiers{0, ui.Shift, ui.Ctrl} {
			for _, key := range []ui.Key{ui.KeyUp, ui.KeyDown, ui.KeyLeft, ui.KeyRight, ui.KeyHome, ui.KeyEnd, ui.KeyPageUp, ui.KeyPageDown} {
				if !list.Shortcut(mods, key) {
					continue
				}
				i := p.cursor
				switch key {
				case ui.KeyUp:
					i--
				case ui.KeyDown:
					i++
				case ui.KeyLeft, ui.KeyPageUp:
					i -= rows
				case ui.KeyRight, ui.KeyPageDown:
					i += rows
				case ui.KeyHome:
					i = 0
				case ui.KeyEnd:
					i = n - 1
				}
				show = max(0, min(i, n-1))
				if mods == ui.Ctrl {
					p.cursor = show
				} else {
					p.choosePort(show, mods)
				}
			}
		}
		if list.Shortcut(ui.Ctrl, ui.KeyA) {
			for i := range n {
				p.chosen.Add(i)
			}
		}
		if list.Shortcut(ui.Ctrl, ui.KeySpace) && p.cursor >= 0 {
			p.choosePort(p.cursor, ui.Ctrl)
		}
		list.Children(func() {
			for i, label := range d.portLabels {
				cell := ui.Text(c, label).NoWrap().Padding(3, 6).Height(height).Shrink(0).Role(ui.RoleListItem).Selected(p.chosen.Has(i))
				if cell.Clicked() {
					p.choosePort(i, cell.ClickModifiers())
					list.Focus()
				}
				if !p.chosen.Has(i) && (cell.Hovered() || p.cursor == i && list.FocusVisible()) {
					cell.Background(theme.SurfaceHover)
				}
				if show == i {
					cell.ScrollIntoView()
				}
			}
		})
		return list
	})
}
