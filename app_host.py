import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import tkinter as tk

from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk
from runtime_jobs import ReadService
from cadence_bootstrap import writer_guard
from reorder import ReorderPage
from window_ui import center, prompt
from window_ui import rewrite_tool
from windows_files import open_files


def page_book(root):
    style = ttk.Style(root)
    style.element_create('PageTab.tab', 'from', 'clam', 'Notebook.tab')
    tab = 'Pages.TNotebook.Tab'
    style.layout(tab, [('PageTab.tab', {'sticky': 'nswe', 'children': [
        ('Notebook.padding', {'sticky': 'nswe', 'children': [
            ('Notebook.focus', {'sticky': 'nswe', 'children': [
                ('Notebook.label', {'sticky': ''})]})]})]})])
    style.configure(tab, padding=(14, 5), background='#e4eaf1', foreground='#243548',
                    bordercolor='#8192a5', lightcolor='#e4eaf1', darkcolor='#8192a5')
    style.map(tab, background=[('selected', '#24558a')], foreground=[('selected', 'white')],
              lightcolor=[('selected', '#24558a')], focuscolor=[('selected', 'white')])
    return ttk.Notebook(root, style='Pages.TNotebook')


def run_app(root_type, main_type, title, scan, target):
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
    kernel.CreateEventW.restype = w.HANDLE
    event = kernel.CreateEventW(None, False, False, r'Local\SparaPortcutCadence.OpenMain.v1')
    exists = c.get_last_error() == 183
    if not event: raise c.WinError()
    handle = w.HANDLE(event)
    try:
        if exists:
            kernel.SetEvent(handle); return
        root = root_type(); root.withdraw()
        root.iconbitmap(default=str(Path(__file__).resolve().parent / 'assets' / 'portcut.ico'))
        root.title(title)
        try:
            guard = writer_guard()
        except OSError as exc:
            root.deiconify(); prompt(root, '无法确认 Cadence 状态', str(exc)); root.destroy(); return
        if guard is not None:
            guard(); root.deiconify()
            prompt(root, 'Cadence 尚未结束', '上一次 Cadence 任务仍可能写入文件。请先结束对应的 Cadence 进程，再重新打开本程序。')
            root.destroy(); return
        book = page_book(root); book.pack(fill='both', expand=True)
        claims = {}; services = []; pages = []
        with ThreadPoolExecutor() as pool:
            for name in ('端口注释转换', '端口裁剪', '端口顺序调整'):
                page = ttk.Frame(book); book.add(page, text=name); pages.append(page)
                services.append(ReadService(root, pool, claims))
            rewrite_tool(pages[0], open_files, services[0])
            main_type(pages[1], services[1])
            ReorderPage(pages[2], services[2], scan, target)
            def close():
                if any(s.pending or s.active or (s.busy and s.cadence_stop is None) for s in services):
                    prompt(root, '任务进行中', '请等待本地文件任务结束后再关闭窗口。'); return
                if any(s.cadence_stop is not None for s in services):
                    if not prompt(root, '停止等待 Cadence？',
                                  '关闭本窗口不会终止 Cadence。外部任务可能仍在写入，请勿修改相关文件。',
                                  accept='停止等待并关闭'): return
                    for service in services:
                        if service.cadence_stop is not None: service.cadence_stop.set()
                root.destroy()
            def poll():
                if kernel.WaitForSingleObject(handle, 0) == 0:
                    root.deiconify(); root.lift()
                root.after(150, poll)
            root.protocol('WM_DELETE_WINDOW', close)
            center(root, reference=(1540, 1030), min_width=780)
            root.deiconify(); poll(); root.mainloop()
    finally:
        kernel.CloseHandle(handle)
