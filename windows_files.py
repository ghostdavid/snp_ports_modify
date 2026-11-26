import ctypes as c
from contextlib import ExitStack
from ctypes import wintypes as w
from uuid import UUID
from window_ui import center_native


PTR = c.c_void_p
OUT = c.POINTER(PTR)
OPEN = ('dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7', 'd57c7288-d4ad-4768-be02-9d969532d960')
SAVE = ('c0b4e2f3-ba21-4773-8dba-335ec946eb8b', '84bccd23-5fde-4cdb-aea4-af64b83d78ab')


def guid(value):
    return (c.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)


def method(obj, index, *argtypes):
    table = c.cast(obj, c.POINTER(c.POINTER(PTR))).contents
    return c.WINFUNCTYPE(c.c_long, PTR, *argtypes)(table[index])


def check(hr):
    if hr < 0:
        raise OSError(f'Windows 文件选择器错误 0x{hr & 0xffffffff:08X}')


def open_files(parent, title, directory, label, pattern, multiple=False, *, save_name=None):
    ole = c.windll.ole32
    window = parent.winfo_toplevel()
    owner = int(str(window.tk.call('wm', 'frame', window._w)), 0)
    cls, iid = SAVE if save_name else OPEN
    with ExitStack() as stack:
        check(ole.CoInitializeEx(None, 2)); stack.callback(ole.CoUninitialize)
        def owned():
            p = PTR()
            stack.callback(lambda: method(p, 2)(p) if p else None)
            return p
        dlg = owned()
        check(ole.CoCreateInstance(guid(cls), None, 1, guid(iid), c.byref(dlg)))
        def call(i, types, *args):
            check(method(dlg, i, *types)(dlg, *args))
        class Filter(c.Structure):
            _fields_ = [('name', w.LPCWSTR), ('spec', w.LPCWSTR)]
        filt = Filter(f'{label} ({pattern})', pattern)
        call(4, [w.UINT, c.POINTER(Filter)], 1, c.byref(filt))
        flags = w.DWORD()
        call(10, [c.POINTER(w.DWORD)], c.byref(flags))
        # FORCEFILESYSTEM | PATHMUSTEXIST | DONTADDTORECENT | NOCHANGEDIR
        flags.value |= 0x40 | 0x800 | 0x02000000 | 8
        flags.value |= 0 if save_name else 0x1000
        if multiple: flags.value |= 0x200
        call(9, [w.DWORD], flags)
        call(17, [w.LPCWSTR], title)
        folder = owned()
        check(c.windll.shell32.SHCreateItemFromParsingName(w.LPCWSTR(directory), None,
              guid('43826d1e-e718-42ee-bc55-a1e261c37bfe'), c.byref(folder)))
        call(12, [PTR], folder)
        if save_name:
            call(15, [w.LPCWSTR], save_name)
            call(22, [w.LPCWSTR], 'csv')
        user = c.windll.user32
        timer_fn = c.WINFUNCTYPE(None, w.HWND, w.UINT, c.c_size_t, w.DWORD)
        @timer_fn
        def position(hwnd, msg, ident, ticks):
            dialog = user.GetLastActivePopup(w.HWND(owner))
            if dialog and dialog != owner and user.IsWindowVisible(w.HWND(dialog)):
                user.KillTimer(None, c.c_size_t(ident)); center_native(dialog, owner)
        user.SetTimer.restype = c.c_size_t
        timer = user.SetTimer(None, 0, 50, position)
        try:
            hr = method(dlg, 3, w.HWND)(dlg, owner)
        finally:
            if timer: user.KillTimer(None, c.c_size_t(timer))
        if hr & 0xffffffff == 0x800704c7: return []
        check(hr)
        def name(item):
            text = PTR()
            check(method(item, 5, w.DWORD, OUT)(item, 0x80058000, c.byref(text)))
            try: return c.wstring_at(text)
            finally: ole.CoTaskMemFree(text)
        if not multiple:
            item = owned(); call(20, [OUT], c.byref(item)); return [name(item)]
        items = owned(); call(27, [OUT], c.byref(items))
        count = w.DWORD()
        check(method(items, 7, c.POINTER(w.DWORD))(items, c.byref(count)))
        result = []
        for i in range(count.value):
            item = owned(); check(method(items, 8, w.DWORD, OUT)(items, i, c.byref(item)))
            result.append(name(item))
        return result
