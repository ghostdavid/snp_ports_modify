"""Embedded worker for the Cadence interpreter. Job parameters are JSON, not code."""
import ctypes
from ctypes import wintypes
import hashlib
import hmac
import json
import os
import stat
import struct


EVENT = r'Local\SparaPortcutCadence.Executing.v1'


def stamp(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_file_attributes & 0x400
            or info.st_nlink != 1 or not info.st_ino):
        raise ValueError('Unsafe output: ' + path)
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def run(plan, send, namespace):
    import curvedb
    seq = 0

    def call(label, fn, *args):
        nonlocal seq
        seq += 1
        step = 'Step %d %s' % (seq, label)
        send(b'P', step + ' started')
        try:
            value = fn(*args)
        except Exception as exc:
            send(b'P', step + ' raised ' + repr(exc))
            raise
        send(b'P', step + ' returned ' + repr(value))
        return value

    total = sum(len(job['outputs']) for job in plan['jobs'])
    done = 0
    for job in plan['jobs']:
        src = job['source']
        before = {}
        opened = []
        send(b'P', 'Loading ' + src)
        call('curvedb.load_curve_files', curvedb.load_curve_files, [src])
        try:
            if job['outputs'][0].get('states'):
                view = call('curvedb.get_view_manager', curvedb.get_view_manager)
                call('view.update_view', view.update_view, dict(Source='S', Method='Amplitude', XLog=False, YLog=True))
            network = call('curvedb.find_network', curvedb.find_network, src)
            for out in job['outputs']:
                path = out['file']
                opts = dict(Network=src, FileName=path, MatrixType='S', CurveFileType='TouchStone', MatrixDataType='RI', FreqUnit='HZ')
                if 'order' in out:
                    call('network.set_matrix_port_rearrangement', network.set_matrix_port_rearrangement, {'SingleMode': out['order']})
                else:
                    rows = [name + ' , ' + state for name, state in zip(job['names'], out['states'])]
                    call('network.set_matrix_reduction', network.set_matrix_reduction, rows)
                    opts.update(Network=out['network'], SaveInAFS=False, PassivityEnforce=False, MixedMode=False)
                before[path] = stamp(path)
                call('curvedb.save_curve', curvedb.save_curve, opts)
                opened.append(out)
            for out in opened:
                path = out['file']
                if 'order' not in out or call('curvedb.find_network', curvedb.find_network, path):
                    call('curvedb.close_curve_files', curvedb.close_curve_files, [path])
        finally:
            call('curvedb.close_curve_files', curvedb.close_curve_files, [src])
        for out in opened:
            path = out['file']
            after = stamp(path)
            if not after or not after[-1] or after == before[path]:
                raise RuntimeError('Output update not confirmed; keeping .ckt: ' + path)
            ckt = os.path.splitext(path)[0] + '.ckt'
            if stamp(ckt) is None:
                send(b'P', 'Skipping missing file: ' + ckt)
            else:
                call('os.remove', os.remove, ckt)
            done += 1
            send(b'P', 'Completed %d/%d: %s' % (done, total, path))
    if plan['close']:
        sigrity = namespace.get('sigrity')
        if sigrity is None:
            import sigrity
        send(b'X')
        call('sigrity.exit', sigrity.exit, False)


def main(namespace, conn, key, nonce, receive):
    def mac(data):
        return hmac.new(key, data, hashlib.sha256).digest()

    length = receive(conn, 8)
    size, = struct.unpack('!Q', length)
    if size > 64 * 1024 * 1024 or not hmac.compare_digest(receive(conn, 32), mac(b'size' + nonce + length)):
        raise ValueError('Invalid job header')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateEventW.restype = wintypes.HANDLE
    handle = kernel.CreateEventW(None, True, False, EVENT)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        conn.sendall(b'G')
        data = receive(conn, size)
        if not hmac.compare_digest(receive(conn, 32), mac(nonce + data)):
            raise ValueError('Invalid job signature')
        plan = json.loads(data.decode('ascii'))
        conn.sendall(b'R')
        conn.settimeout(None)
    except BaseException:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise

    def send(kind, text=None):
        frame = kind
        if text is not None:
            data = text.encode('utf8', 'replace')[:32768]
            frame += struct.pack('!I', len(data)) + data
        try:
            conn.sendall(frame)
        except OSError:
            pass

    try:
        run(plan, send, namespace)
    except Exception as exc:
        # Native work may continue after an error. Process exit releases the guard.
        send(b'E', type(exc).__name__ + ': ' + str(exc))
        raise
    kernel.CloseHandle(wintypes.HANDLE(handle))
    send(b'D')
