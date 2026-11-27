"""Read-only Touchstone inspection and transactional header replacement."""
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from port_names import ansys_names, sort_fields
from snp_scan import scan_file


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
    clean_data: bool = False
    scan: object = field(default=None, repr=False)
    result: tuple = field(default=(), repr=False)

    @property
    def vendor(self):
        return self.scan.vendor if self.scan is not None else 'generic'


def stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def cadence_name(k, name):
    return ansys_names([name], start=k)[0]


def cadence_fields(name):
    # No independent component/pin map is available to this legacy API.
    return None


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


_SOURCE = re.compile(rb'^([ \t]*![ \t]*Generated from:)[^\r\n]*')
_AUX = re.compile(rb'![ \t]*Port[ \t]+[0-9]+[ \t]*=[ \t]*\S.*')
_NET_LIST = re.compile(rb'![ \t]*(?:GNDNET|NETSLIST)(?:[ \t]+.*)?', re.I)
_QUOTED = re.compile(rb'"([^"\r\n]*)"')
_DIFF = re.compile(rb'[ \t]*![ \t]*"[^"\r\n]*"(?:[ \t]+"[^"\r\n]*"){10}[ \t]*')


def _comments(lines):
    return '\n'.join(raw.rstrip(b'\r\n').decode('utf8', 'backslashreplace')
                     for raw in lines if raw.lstrip().startswith(b'!'))


def _diff(raw, before, after):
    if not _DIFF.fullmatch(raw.rstrip(b'\r\n')):
        raise ValueError('差分声明必须有 11 个双引号字段。')
    tokens = list(_QUOTED.finditer(raw))
    values = [t[1].decode('utf8') for t in tokens]
    if not all(values[:3]):
        raise ValueError('差分通道和绑定网名不能为空。')
    for j in reversed(range(4)):
        idx = values[7+j]
        if not re.fullmatch('[0-9]+', idx) or int(idx) >= len(before):
            raise ValueError(f'差分通道 {values[0]} 的主表索引无效：{idx}')
        i = int(idx)
        net = before[i].partition('::')[2]
        if before[i] != values[3+j] or (net and values[1+j%2] != net):
            raise ValueError(f'差分通道 {values[0]} 的端口或网名与索引 {i} 不符。')
        a, b = tokens[3+j].span(1)
        raw = raw[:a] + after[i].encode('utf8') + raw[b:]
    return raw


def _simplify(scan):
    result = list(scan.header)
    names = list(scan.names)
    if len(names) != scan.count or len(scan.table_lines) != scan.count:
        raise ValueError('Cadence 主表条数与后缀不符。')
    for k, pos in enumerate(scan.table_lines, 1):
        if names[k-1] == str(k):
            names[k-1] = f'Port{k}::'
            result[pos] = re.sub(rb'(![ \t]*)[0-9]+', rb'\g<1>' + names[k-1].encode(), result[pos], count=1)
    table = set(scan.table_lines)
    for i, raw in enumerate(result):
        if i in table:
            continue
        if _AUX.fullmatch(raw.strip()) or _NET_LIST.fullmatch(raw.strip()):
            result[i] = b''
        else:
            result[i] = _SOURCE.sub(rb'\1', raw, count=1)
    for i in scan.diff_lines:
        result[i] = _diff(result[i], scan.names, names)
    return tuple(result)


def simplified_lines(src, p):
    for raw, result in zip(p.scan.header, p.result, strict=True):
        yield raw, result, False, True
    src.seek(p.offset)
    if p.clean_data and p.has_data:
        for raw in src:
            yield raw, b'' if raw.lstrip().startswith(b'!') else raw, True, False


def cadence_preview(p, progress=None):
    p.result = _simplify(p.scan)
    changed = any(a != b for a, b in zip(p.scan.header, p.result))
    removed = 0
    if p.clean_data and p.has_data:
        with p.path.open('rb') as src:
            _check_stamp(src, p)
            src.seek(p.offset)
            next_report = p.offset
            while raw := src.readline():
                removed += raw.lstrip().startswith(b'!')
                if progress and src.tell() >= next_report:
                    progress(f'扫描数据段整行注释：{src.tell() // 1024:,} KiB')
                    next_report = src.tell() + 262144
            _check_stamp(src, p)
    p.mode = 'simplify' if changed or removed else 'none'
    p.text = _comments(p.result)
    p.note += '\n' + ('精简预览（只读）' if p.mode == 'simplify' else '没有可精简的内容')
    p.note += f'；数据段待删整行注释：{removed} 行' if p.clean_data else '；仅处理抬头'
    return p


def inspect(path, progress=None, *, read_matrix=False, clean_data=False):
    path = Path(path)
    s = scan_file(path, read_matrix=read_matrix, progress=progress)
    eol = next(('\r\n' if raw.endswith(b'\r\n') else '\n' for raw in s.header if raw.endswith(b'\n')), '\n')
    note = list(s.notes)
    note.append({'unchecked':'仅读取抬头，未核验首频点。','absent':'没有网络频点，不补数据。',
                 'verified':'已核验首频点。','truncated':'首频点在文件末尾截断，仅转换抬头，不补数据。',
                 'invalid':'首频点无效，不可覆盖。'}[s.first_status])
    prefix = s.bom + b''.join(raw for raw in s.header if not raw.lstrip().startswith(b'!'))
    p = Preview(path, s.stamp, _comments(s.header), '', '\n'.join(note), s.count, prefix,
                s.offset, eol, has_data=s.offset < s.stamp[2] and s.first_status != 'absent',
                read_matrix=read_matrix, clean_data=clean_data and s.vendor == 'cadence', scan=s)
    if s.errors or s.first_status == 'invalid' or not s.count:
        return _blocked(p, '\n'.join(s.errors) or '无法确认端口数或首频点布局。')
    try:
        return _preview(p, progress)
    except ValueError as e:
        return _blocked(p, str(e))


def _blocked(p, reason):
    p.mode = 'none'; p.text = p.original; p.note += '\n不可覆盖：' + reason
    return p


def _preview(p, progress):
    s = p.scan
    if s.vendor == 'cadence':
        # A header-only scan may stop at a TS2 noise/end boundary instead of a frequency.
        if p.clean_data and p.has_data and s.first_status == 'unchecked':
            with p.path.open('rb') as src:
                _check_stamp(src, p)
                src.seek(s.offset)
                while chunk := src.read(4096):
                    if leading := chunk.lstrip(b' \t'):
                        p.has_data = leading[:1] in b'+-.0123456789'
                        break
        return cadence_preview(p, progress)
    if s.vendor == 'ansys' and len(s.names) == s.count:
        names = ansys_names(s.names)
    elif s.vendor in ('ads', 'generic') and s.numeric_confirmed:
        names = [f'Port{k}::' for k in range(1, s.count + 1)]
        p.note += '\n矩阵位置已确认；未提供物理端口名称。'
    else:
        p.text = p.original; p.mode = 'none'; p.note += '\n没有可靠映射或独立矩阵位置依据（只读）。'
        return p
    p.text = '\n'.join(['!Generated from:', *('! ' + name for name in names)])
    validated_lines(p, p.text)
    return p


def validated_lines(p, text):
    text = text.replace('\r\n', '\n')
    if any(ord(c) < 32 and c not in '\t\n' for c in text) or any(c in text for c in '\x85\u2028\u2029'):
        raise ValueError('草稿含控制字符或不支持的换行。')
    lines = text.split('\n')
    if lines[0].strip() != '!Generated from:':
        raise ValueError('首行必须为 !Generated from:。')
    if any(s.strip() and not s.lstrip().startswith('!') for s in lines):
        raise ValueError('右栏只能包含 ! 注释和空行。')
    names = []
    for k in range(1, p.count+1):
        name = lines[k].strip()[1:].strip() if k < len(lines) else ''
        if '::' not in name or (re.fullmatch(r'Port[0-9]+::', name) and name != f'Port{k}::'):
            raise ValueError(f'第 {k+1} 行：请填写完整名，无物理名称时使用 ! Port{k}::。')
        sort_fields(name, k)
        if name.startswith(('"', '.')) or re.match(r'(?:Generated from:|Port\s*\[|Port\s+\d+\s*=)', name, re.I):
            raise ValueError(f'第 {k+1} 行会被读为结构声明，而非主表名称。')
        names.append(name)
    extra = lines[p.count+1:]
    if extra and extra[0].strip() not in ('','!'):
        raise ValueError('附加注释前请用单独的 ! 行分隔。')
    in_diff = seen_diff = False
    for line in extra:
        body = line.strip().removeprefix('!').strip()
        if body == '.DiffChannels' and not seen_diff:
            in_diff = seen_diff = True
        elif body == '.EndDiffChannels' and in_diff:
            in_diff = False
        elif in_diff:
            _diff(line.encode('utf8'), names, names)
        elif re.match(r'(?:Generated from:|Port\s*\[|\d+\s+Port Network Data|\.\w*DiffChannels|\")', body, re.I):
            raise ValueError(f'附加注释含重复或冲突的声明：{body}')
    if in_diff:
        raise ValueError('差分段缺少 !.EndDiffChannels。')
    return lines


def _check_stamp(src, p):
    if stamp(os.fstat(src.fileno())) != p.stamp:
        raise ValueError('源文件在预览后已变化，请重新预览。')


def _check_target(p):
    for path in (p.path, *p.path.absolute().parents):
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('源路径包含链接或重解析点，不予覆盖。')
    st = p.path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stamp(st) != p.stamp:
        raise ValueError('源文件已变化或不是单一链接的普通文件，不予覆盖。')


def _converted_header(p, lines):
    s = p.scan
    anchor = min(s.source_lines, default=0)
    for i, raw in enumerate(s.header):
        if i == anchor:
            yield (p.newline.join(lines) + p.newline).encode('utf8')
            # Do not let an unrelated preserved comment become an extra main-table row.
            following = next((row for j, row in enumerate(s.header) if j >= i and j not in s.source_lines), b'')
            if len(lines) == p.count + 1 and following.lstrip().startswith(b'!') and b'::' in following:
                yield b'!' + p.newline.encode()
        if i not in s.source_lines:
            yield raw
        elif not raw.lstrip().startswith(b'!'):
            raise ValueError('转换范围包含非注释行，拒绝覆盖。')


def replace_header(p, text):
    if p.mode not in ('convert', 'simplify'):
        raise ValueError('没有可转换或可精简的内容。')
    lines = validated_lines(p, text) if p.mode == 'convert' else None
    path = p.path; temp = None
    _check_target(p)
    try:
        with path.open('rb') as src, tempfile.NamedTemporaryFile(dir=path.parent, suffix=path.suffix, delete=False) as dst:
            temp = Path(dst.name)
            _check_stamp(src, p)
            dst.write(p.scan.bom)
            if lines is None:
                for _, result, _, _ in simplified_lines(src, p):
                    dst.write(result)
            else:
                dst.writelines(_converted_header(p, lines))
                src.seek(p.offset)
            shutil.copyfileobj(src, dst)
            _check_stamp(src, p)
            dst.flush(); os.fsync(dst.fileno())
        check = scan_file(temp, read_matrix=False)
        expected = ([line.strip()[1:].strip() for line in lines[1:p.count+1]] if lines is not None else
                    [f'Port{k}::' if name == str(k) else name for k,name in enumerate(p.scan.names, 1)])
        if check.errors or check.vendor != 'cadence' or list(check.names) != expected:
            raise ValueError('目标抬头无法一致回读，未覆盖。' + '\n'.join(check.errors))
        _check_target(p)
        with path.open('rb') as current:
            _check_stamp(current, p)
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
