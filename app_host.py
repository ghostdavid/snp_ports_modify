import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import tkinter as tk

from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk
from runtime_jobs import ReadService
from reorder import ReorderPage
from window_ui import center, prompt
from window_ui import rewrite_tool
from windows_files import open_files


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
        book = ttk.Notebook(root); book.pack(fill='both', expand=True)
        claims = {}; services = []; pages = []
        with ThreadPoolExecutor() as pool:
            for name in ('端口注释转换', '端口裁剪', '端口顺序调整'):
                page = ttk.Frame(book); book.add(page, text=name); pages.append(page)
                services.append(ReadService(root, pool, claims))
            rewrite_tool(pages[0], open_files, services[0])
            main_type(pages[1], services[1])
            ReorderPage(pages[2], services[2], scan, target)
            def close():
                if any(s.busy or s.pending or s.active for s in services):
                    prompt(root, '任务进行中', '请等待任务结束后再关闭窗口。'); return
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
