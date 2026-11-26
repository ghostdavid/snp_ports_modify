import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import tkinter as tk

from runtime_jobs import ReadService
from window_ui import rewrite_tool
from windows_files import open_files


def run_app(root_type, main_type):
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
        service = ReadService(root)
        windows = {}
        def show(kind):
            name = '主窗口' if kind == 'main' else 'S参数端口注释转换'
            service.record('打开' + name)
            window = windows.get(kind)
            if window and window.winfo_exists():
                if window.state() == 'iconic': window.deiconify()
                window.lift(); return
            if kind == 'main':
                window = main_type(root, service, lambda: show('tool')).root
            else:
                window = rewrite_tool(root, open_files, service)
            windows[kind] = window
            def close():
                if service.busy and len(windows) == 1:
                    from window_ui import prompt
                    prompt(window, '裁剪任务进行中', '请等待当前任务结束后再关闭最后一个窗口。')
                    return
                service.record('关闭' + name)
                if kind == 'main': service.viewer = None
                window.destroy(); windows.pop(kind, None)
                if not windows: root.destroy()
            window.protocol('WM_DELETE_WINDOW', close)
        def poll():
            if kernel.WaitForSingleObject(handle, 0) == 0: show('main')
            root.after(150, poll)
        show('main'); poll(); root.mainloop()
        service.pool.shutdown(wait=False, cancel_futures=True)
    finally:
        kernel.CloseHandle(handle)
