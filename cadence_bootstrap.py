"""Fixed entry point executed inside the Cadence Python interpreter."""
import hashlib
import hmac
import os
import socket
import struct
import stat


WRITER_EVENT = r'Local\SparaPortcutCadence.Executing.v1'


def writer_guard(create=False):
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    if create:
        kernel.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
        kernel.CreateEventW.restype = w.HANDLE
        handle = kernel.CreateEventW(None, True, False, WRITER_EVENT)
    else:
        kernel.OpenEventW.argtypes = [w.DWORD, w.BOOL, w.LPCWSTR]
        kernel.OpenEventW.restype = w.HANDLE
        handle = kernel.OpenEventW(0x100000, False, WRITER_EVENT)
        if not handle and ctypes.get_last_error() == 2:
            return None
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return lambda: kernel.CloseHandle(w.HANDLE(handle))


def output_stamp(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('Not a regular output file: ' + path)
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size



def receive(stream, count):
    data = bytearray()
    while len(data) < count:
        part = stream.recv(min(65536, count - len(data)))
        if not part:
            raise EOFError('Cadence connection closed')
        data.extend(part)
    return bytes(data)


def digest(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def execute_job(namespace):
    port = int(os.environ.pop('PORTCUT_JOB_PORT'))
    key = bytes.fromhex(os.environ.pop('PORTCUT_JOB_KEY'))
    with socket.create_connection(('127.0.0.1', port), 30) as stream:
        nonce = os.urandom(32)
        stream.sendall(nonce + digest(key, b'client' + nonce))
        length = receive(stream, 8)
        tag = receive(stream, 32)
        if not hmac.compare_digest(tag, digest(key, b'size' + nonce + length)):
            raise ValueError('Invalid task sender')
        release_guard = writer_guard(create=True)
        try:
            stream.sendall(b'G')
            code = receive(stream, struct.unpack('!Q', length)[0])
            if not hmac.compare_digest(receive(stream, 32), digest(key, nonce + code)):
                raise ValueError('Invalid task signature')
            stream.sendall(b'R'); stream.settimeout(None)
        except BaseException:
            release_guard()
            raise
        def signal(status):
            try:
                stream.sendall(status)
            except OSError:
                pass
        def message(kind, text):
            data = text.encode('utf-8', 'replace')[:32768]
            try:
                stream.sendall(kind + struct.pack('!I', len(data)) + data)
            except OSError:
                pass
        sequence = [0]
        def call(name, action):
            sequence[0] += 1
            step = 'Step %d %s' % (sequence[0], name)
            message(b'P', step + ' started')
            try:
                result = action()
            except Exception as exc:
                message(b'P', '%s raised %s: %s' % (step, type(exc).__name__, exc))
                raise
            message(b'P', '%s returned %r' % (step, result))
            return result
        before_save = {}
        def remember(path):
            before_save[path] = output_stamp(path)
        def require_update(path):
            current = output_stamp(path)
            if not current or not current[-1] or current == before_save[path]:
                raise RuntimeError('Output update not confirmed; keeping .ckt: ' + path)
        namespace['_portcut_before_save'] = remember
        namespace['_portcut_require_update'] = require_update
        namespace['_portcut_call'] = call
        namespace['_portcut_progress'] = lambda text: message(b'P', text)
        namespace['_portcut_closing'] = lambda: signal(b'X')
        try:
            exec(compile(code, '<Cadence port cut>', 'exec'), namespace)
            release_guard()
            signal(b'D')
        except Exception as exc:
            # On failure native work may still be pending: keep the handle until process exit.
            message(b'E', '%s: %s' % (type(exc).__name__, exc))
            raise


if __name__ == '__main__' or 'PORTCUT_JOB_KEY' in os.environ and __name__ != 'cadence_bootstrap':
    execute_job(dict(globals()))
