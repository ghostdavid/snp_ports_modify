"""Read-only Touchstone inspection and transactional header replacement."""
import codecs
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from math import isfinite
from pathlib import Path


@dataclass
class Preview:
    path: Path
    stamp: tuple
    original: str
    text: str
    note: str
    count: int
    prefix: bytes
    offset: int
    newline: str
    mode: str = 'convert'
    has_data: bool = False
    read_matrix: bool = False


def stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def ads_columns(labels, n, representation, matrix, order):
    if representation != 'ma':
        raise ValueError('仅有 MA 列对的可靠识别规则，不能确认此 ADS 列布局。')
    indices = []
    for a, b in zip(labels[::2], labels[1::2], strict=True):
        m = re.fullmatch(r'mags(\d+)', a, re.I)
        if not m or b.lower() != 'angs' + m[1]:
            raise ValueError(f'ADS 列对不匹配：{a} {b}')
        s = m[1]
        pairs = [(i, j) for k in range(1, len(s)) for i, j in [(int(s[:k]), int(s[k:]))]
                 if 1 <= i <= n and 1 <= j <= n and f'{i}{j}' == s]
        if len(pairs) != 1:
            raise ValueError(f'ADS 下标越界或有多种解释：{s}')
        indices.append(pairs[0])
    expected = n*n if matrix == 'full' else n*(n+1)//2
    if len(set(indices)) != expected or len(indices) != expected or any(
        matrix == 'upper' and i > j or matrix == 'lower' and i < j for i,j in indices
    ):
        raise ValueError('ADS 矩阵列缺失、重复或与矩阵格式不符。')
    if n == 1:
        layout = [(1, 1)]
    elif n == 2 and matrix == 'full':
        layout = [(1,1),(2,1),(1,2),(2,2)] if order == '21_12' else [(1,1),(1,2),(2,1),(2,2)]
    elif n == 4 and matrix == 'full':
        layout = sorted(indices)
    else:
        return '列对完整；预期列顺序未经确认。'
    if indices != layout:
        raise ValueError('ADS 矩阵列顺序与声明或已知布局不符。')
    return '列对完整，列头顺序符合已知布局。'


def cadence_name(k, name):
    dotted = re.fullmatch(r'([^.:]+)\.([^.:]+)\.([^.:]+)', name)
    terminal = re.fullmatch(r'(.+)_(T\d+)', name)
    colon = re.fullmatch(r'([^:]+):([^:]+)', name)
    if sum(bool(x) for x in (dotted, terminal, colon)) == 1:
        if colon:
            return f'Port{k}_{colon[1]}::{colon[2]}'
        if terminal:
            return f'Port{k}_{terminal[2]}::{terminal[1]}'
        comp, pin, net = dotted.groups()
        candidate = f'Port{k}_{comp}_{pin}::{net}'
        if cadence_fields(candidate) == dotted.groups():
            return candidate
    # Preserve an opaque source name rather than inventing a pin or network.
    return f'Port{k}_{name}::'


def cadence_fields(name):
    if name.count('::') == 1:
        left, net = name.split('::')
        prefix = re.match(r'(?:Port[0-9]+_)+', left)
        if prefix and net:
            comp, _, pin = left[prefix.end():].rpartition('_')
            if comp and pin:
                return comp, pin, net
    return None


_SOURCE = re.compile(rb'^([ \t]*![ \t]*Generated from:)[^\r\n]*')
_AUX = re.compile(rb'![ \t]*Port[ \t]+[0-9]+[ \t]*=[ \t]*\S.*')


_NET_LIST = re.compile(rb'![ \t]*(?:GNDNET|NETSLIST)(?:[ \t]+.*)?', re.I)


def simplified_lines(src, p):
    if p.prefix.startswith(codecs.BOM_UTF8):
        src.seek(3)
    legacy_index = None
    while True:
        pos = src.tell()
        if pos >= p.offset and not p.read_matrix:
            break
        raw = src.readline()
        if not raw:
            break
        tail = p.has_data and pos >= p.offset
        result = raw
        if tail and raw.lstrip().startswith(b'!'):
            result = b''
        elif pos < p.offset:
            if _AUX.fullmatch(raw.strip()) or _NET_LIST.fullmatch(raw.strip()):
                result = b''
            else:
                result = _SOURCE.sub(rb'\1', raw, count=1)
            if _SOURCE.match(raw):
                legacy_index = 1
            elif legacy_index is not None and raw.lstrip().startswith(b'!'):
                name = raw.strip()[1:].strip()
                if name == str(legacy_index).encode():
                    result = re.sub(rb'(![ \t]*)[0-9]+', rb'\g<1>Port' + name + b'::', raw, count=1)
                elif name.count(b'::') != 1 or not result:
                    legacy_index = None
                if legacy_index is not None:
                    legacy_index += 1
            else:
                legacy_index = None
        yield raw, result, tail, pos < p.offset


def cadence_preview(p, progress=None):
    cleaned = []; removed = 0; changed = False; rows = 0; table = False
    with p.path.open('rb') as src:
        if stamp(os.fstat(src.fileno())) != p.stamp:
            raise ValueError('文件已变化，请重新选择。')
        total = os.fstat(src.fileno()).st_size
        scanned = 0; next_report = 0
        for raw, result, tail, header in simplified_lines(src, p):
            scanned += len(raw)
            if progress and scanned >= next_report:
                progress(f'扫描精简项 {min(99, scanned * 100 // max(1, total))}%')
                next_report = scanned + max(65536, total // 100)
            changed |= raw != result
            if not header:
                removed += int(tail and not result)
                continue
            if result.lstrip().startswith(b'!'):
                cleaned.append(result.rstrip(b'\r\n').decode('utf8'))
            if _SOURCE.match(raw):
                table = True
            elif table:
                comment = raw.strip().removeprefix(b'!').strip()
                if (raw.lstrip().startswith(b'!') and not comment.startswith((b'"', b'.'))
                        and result and not _AUX.fullmatch(raw.strip()) and (comment == str(rows+1).encode()
                        or (comment.count(b'::') == 1 and comment.partition(b'::')[0].strip()))):
                    rows += 1
                else:
                    table = False
    if rows != p.count:
        raise ValueError(f'Cadence 主表有 {rows} 条，与后缀 {p.count} 端口不符。')
    p.text = '\n'.join(cleaned)
    p.note = '精简预览（只读）；' + (f'数据段待删注释：{removed} 行' if p.read_matrix else '仅处理抬头')
    p.mode = 'simplify' if changed else 'none'
    return p


def inspect(path, progress=None, *, read_matrix=False):
    path = Path(path)
    suffix = re.fullmatch(r'\.s([1-9][0-9]*)p', path.suffix, re.I)
    if not suffix:
        raise ValueError('无有效 .sNp 后缀。')
    n = int(suffix[1]); comments = []; preserved = bytearray(); options = []
    matrix, order = 'full', '21_12'
    metadata = {}
    v2 = network = False
    first = None
    newline = '\n'
    with path.open('rb') as src:
        initial = stamp(os.fstat(src.fileno()))
        if src.read(3) == codecs.BOM_UTF8:
            preserved.extend(codecs.BOM_UTF8)
        else:
            src.seek(0)
        next_report = 65536
        while True:
            pos = src.tell()
            if not read_matrix:
                leading = src.peek(1).lstrip(b' \t')
                while not leading and src.peek(1):
                    src.read(len(src.peek(1))); leading = src.peek(1).lstrip(b' \t')
                if leading and leading[:1] not in (b'!', b'#', b'[', b'\r', b'\n'):
                    if leading[:1] not in b'0123456789.+-' or (v2 and not network):
                        raise ValueError('无法确定网络数据起点。')
                    offset = pos
                    break
                src.seek(pos)
            raw = src.readline()
            if progress and pos >= next_report:
                progress(f'已读取 {pos // 1024:,} KiB')
                next_report = pos + 262144
            if not raw:
                if first is None:
                    offset = pos
                break
            data = raw.partition(b'!')[0].strip()
            if first is not None and (not data or data.startswith(b'[')):
                if data: break
                continue
            if first is None:
                if raw.lstrip().startswith(b'!'):
                    comments.append(raw.rstrip(b'\r\n').decode('utf8'))
                    newline = '\r\n' if raw.endswith(b'\r\n') else '\n'
                    continue
                if not data or data.startswith((b'#', b'[')):
                    preserved.extend(raw)
                    if data.startswith(b'#'):
                        m = re.fullmatch(rb'#\s*(?:[kmgt]?hz)\s+s\s+(ri|ma|db)\s+r\s+\S+', data, re.I)
                        if not m or not isfinite(float(data.split()[-1])):
                            raise ValueError('无法确认 S 参数选项或参考阻抗。')
                        fields = data[1:].lower().split()
                        options.append((fields[0], fields[1], fields[2].decode(), float(fields[4])))
                    elif data.startswith(b'['):
                        key, sep, val = data.lower().partition(b']'); val = val.strip(); v2 = True
                        if sep and key in (b'[end', b'[noise data'):
                            del preserved[-len(raw):]
                            offset = pos
                            break
                        if not sep or key not in (b'[version', b'[number of ports', b'[number of frequencies', b'[matrix format', b'[two-port data order', b'[reference', b'[network data'):
                            raise ValueError('含未支持的 Touchstone 结构，不能安全覆盖。')
                        if key in metadata and metadata[key] != val:
                            raise ValueError(f'Touchstone 声明冲突：{key.decode()}]。')
                        metadata[key] = val
                        if key == b'[number of ports' and int(val) != n: raise ValueError('[Number of Ports] 与后缀不符。')
                        if key == b'[matrix format': matrix = val.decode('ascii')
                        if key == b'[two-port data order': order = val.decode('ascii')
                        if key == b'[network data': network = True
                    continue
                if v2 and not network: raise ValueError('无法确定网络数据起点。')
                offset = pos
            tokens = data.split()
            if not all(isfinite(float(t)) for t in tokens): raise ValueError('首频点数值无效。')
            if first is not None and len(tokens) % 2: break
            if first is None:
                first = len(tokens)-1
                if first % 2: break
            else: first += len(tokens)
    if len(set(options)) > 1:
        raise ValueError('Touchstone 选项行的单位、参数、数据表示或参考阻抗冲突，不能覆盖。')
    if not options or matrix not in ('full','upper','lower') or order not in ('21_12','12_21'):
        raise ValueError('选项或矩阵格式缺失或不明确。')
    expected = n*n if matrix == 'full' else n*(n+1)//2
    if first is not None and first > expected*2:
        raise ValueError(f'{path.suffix}，{matrix}：首频点标量数超出预期 {expected*2}。')
    lines = [s.strip()[1:].strip() for s in comments]
    p = Preview(path, initial, '\n'.join(comments), '', '', n, bytes(preserved), offset, newline, has_data=first is not None, read_matrix=read_matrix)
    if any(s.startswith('Generated from:') for s in lines):
        if sum(s.startswith('Generated from:') for s in lines) != 1:
            raise ValueError('重复的 Cadence 来源标记，无法确认主表。')
        return cadence_preview(p, progress)
    mapping = {}; declarations = []; labels = []; in_labels = False
    for s in lines:
        if re.match(r'Port\s*\[', s, re.I):
            m = re.fullmatch(r'Port\[(\d+)\]\s*=\s*(.+)', s, re.I)
            if not m or not 1 <= int(m[1]) <= n or int(m[1]) in mapping: raise ValueError(f'编号无效或重复：{s}')
            mapping[int(m[1])] = m[2]
        m = re.fullmatch(r'(\d+) Port Network Data from (.+) block', s, re.I)
        if m: declarations.append(int(m[1]))
        words = s.split()
        if words and words[0].lower() == 'freq':
            if labels: raise ValueError('重复的 ADS 列头。')
            in_labels = True; labels.extend(words[1:])
        elif in_labels and words and re.match(r'(?:mag|ang)s', words[0], re.I): labels.extend(words)
        else: in_labels = False
    rows = ['!Generated from:']; notes = []
    if mapping:
        if declarations or labels or len(mapping) != n: raise ValueError(f'后缀 {n} 端口，映射 {len(mapping)} 条；映射不完整或厂商信息冲突。')
        for k in range(1,n+1):
            rows.append('! ' + cadence_name(k, mapping[k]))
    elif declarations:
        if declarations != [n] or not labels: raise ValueError(f'ADS 声明 {declarations} 与 {n} 端口或矩阵列头不一致。')
        notes.append(ads_columns(labels,n,options[0][2],matrix,order))
        notes.append('数字端口兼容主表；可直接转换或补充物理名称。')
        rows.extend(f'! Port{k}::' for k in range(1, n + 1))
    else:
        p.mode = 'none'; p.text = p.original; p.note = '未识别可转换的端口映射（只读）'
        return p
    if not read_matrix:
        notes.append('仅读取抬头，未核验频点。')
    elif first != expected*2:
        notes.append('频点数据缺失或不完整，仅转换抬头。')
    return Preview(path, initial, '\n'.join(comments), '\n'.join(rows), '\n'.join(notes) or f'已确认 {n} 端口（首频点核验）。', n, bytes(preserved), offset, newline)


def validated_lines(p, text):
    lines = text.split('\n')
    if not lines or lines[0].strip() != '!Generated from:': raise ValueError('首行必须为 !Generated from:。')
    if any(s.strip() and not s.lstrip().startswith('!') for s in lines): raise ValueError('右栏只能包含 ! 注释和空行。')
    for k in range(1,p.count+1):
        name = lines[k].strip()[1:].strip() if k < len(lines) else ''
        prefix = re.match(r'Port(\d+)_', name)
        if re.fullmatch(r'Port[0-9]+::', name) and name != f'Port{k}::':
            raise ValueError(f'第 {k+1} 行：无物理名称时请使用 ! Port{k}::。')
        left, sep, _ = name.rpartition('::')
        if (not sep or not left.strip() or name.count('::') != 1
                or (prefix and (int(prefix[1]) != k or not left[prefix.end():].strip()))):
            raise ValueError(f'第 {k+1} 行：请填写矩阵端口 {k} 的完整名称，无物理名称时使用 ! Port{k}::。')
    if len(lines)>p.count+1 and lines[p.count+1].strip() not in ('','!'): raise ValueError('主表条数不符；附加注释前请用单独的 ! 行分隔。')
    return lines


def replace_header(p, text):
    if p.mode == 'none':
        raise ValueError('没有可转换或可精简的内容。')
    lines = validated_lines(p, text) if p.mode == 'convert' else None
    path = p.path; temp = None
    def check(src):
        if path.is_symlink(): raise ValueError('源路径为符号链接，不予覆盖。')
        st = os.fstat(src.fileno())
        if st.st_nlink != 1: raise ValueError('源文件不是单一硬链接，不予覆盖。')
        if stamp(st) != p.stamp: raise ValueError('源文件在预览后已变化，请关闭后重新预览。')
    if path.is_symlink(): raise ValueError('源路径为符号链接，不予覆盖。')
    try:
        with path.open('rb') as src, tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as dst:
            temp = Path(dst.name)
            check(src)
            bom = p.prefix.startswith(codecs.BOM_UTF8)
            if bom: dst.write(codecs.BOM_UTF8)
            if lines is None:
                for _, result, _, _ in simplified_lines(src, p):
                    dst.write(result)
                if not p.read_matrix:
                    src.seek(p.offset); shutil.copyfileobj(src, dst)
            else:
                dst.write((p.newline.join(lines)+p.newline).encode('utf8')); dst.write(p.prefix[3:] if bom else p.prefix)
                src.seek(p.offset); shutil.copyfileobj(src,dst)
            dst.flush(); os.fsync(dst.fileno())
        with path.open('rb') as current:
            check(current)
        os.replace(temp,path)
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
