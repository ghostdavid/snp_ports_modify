"""Shared, read-only scan of the Touchstone header and optionally its first network point."""
import codecs
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from math import isfinite
from pathlib import Path


@dataclass
class Scan:
    stamp: tuple
    count: int
    header: list[bytes] = field(default_factory=list)
    bom: bytes = b''
    offset: int = 0
    vendor: str = 'generic'
    names: list[str] = field(default_factory=list)
    source_lines: set[int] = field(default_factory=set)
    table_lines: list[int] = field(default_factory=list)
    diff_lines: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    first_status: str = 'unchecked'
    numeric_confirmed: bool = False
    matrix: str = 'full'
    order: str = '21_12'
    first_values: int | None = None  # Scalar count, excluding the frequency.
    has_data: bool = False


def _stamp(src):
    st = os.fstat(src.fileno())
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


_NUMBER = re.compile(rb'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?')


def _number(token):
    return bool(_NUMBER.fullmatch(token)) and isfinite(float(token))


def _uint(text):
    # Physical indices/declarations cannot reasonably exceed the byte offset range.
    if re.fullmatch(r'[0-9]+', text) and len(text.lstrip('0')) <= 19:
        return int(text.lstrip('0') or '0')
    return -1


def _option(raw):
    words = raw[1:].lower().split()
    if (len(words) == 5 and words[0] in (b'hz', b'khz', b'mhz', b'ghz', b'thz')
            and words[1] == b's' and words[2] in (b'ma', b'ri', b'db') and words[3] == b'r'
            and _number(words[4])):
        try:
            z = Decimal(words[4].decode('ascii'))
            if z > 0:
                return words[0], words[2], z
        except InvalidOperation:
            pass
    raise ValueError('无法确认频率单位、S 参数、表示法或正参考阻抗。')


def _keyword(data, meta, scan):
    m = re.fullmatch(rb'\[([^\]]+)\]\s*(.*)', data.lower())
    if not m:
        raise ValueError('Touchstone 结构声明无效。')
    key, value = m.groups()
    if key in (b'number of ports', b'number of frequencies', b'number of noise frequencies'):
        value = _uint(value.decode('ascii'))
        if value < (1 if key == b'number of ports' else 0):
            raise ValueError('Touchstone 数量声明无效。')
        if key == b'number of ports' and scan.count and value != scan.count:
            scan.errors.append(f'[Number of Ports] {value} 与后缀 {scan.count} 冲突。')
    elif key == b'matrix format' and value in (b'upper', b'lower', b'full'):
        scan.matrix = value.decode()
    elif key == b'two-port data order' and value in (b'12_21', b'21_12'):
        scan.order = value.decode()
        if scan.count not in (0, 2):
            raise ValueError('[Two-Port Data Order] 仅适用于二端口。')
    elif key == b'reference' and value and all(_number(v) and float(v) > 0 for v in value.split()):
        value = tuple(Decimal(v.decode()) for v in value.split())
    elif key == b'version' and value in (b'2.0', b'2.1'):
        pass
    elif key in (b'network data', b'noise data', b'end') and not value:
        pass
    else:
        raise ValueError(f'不支持或无效的 Touchstone 声明：[{key.decode("ascii", "replace")}]。')
    if key in meta and (meta[key] != value or key == b'network data'):
        raise ValueError(f'Touchstone 重复结构声明冲突：[{key.decode()}]。')
    meta[key] = value
    return key


def _leading(src):
    """Peek through indentation, never materializing a numeric row in header-only mode."""
    while buf := src.peek(1):
        stripped = buf.lstrip(b' \t')
        src.read(len(buf) - len(stripped))
        if stripped:
            return stripped[:1]
    return b''


def _frequency_prefix(src):
    token = bytearray()
    while buf := src.peek(1):
        end = re.search(rb'[\s!]', buf)
        size = end.start() if end else len(buf)
        if len(token) + size > 1024:
            return False
        token.extend(src.read(size))
        if end:
            break
    return _number(bytes(token))


def _first(src, scan, n, report):
    expected = n*n if scan.matrix == 'full' else n*(n+1)//2
    total = None
    eof = False
    for raw in src:
        report(src.tell())
        data = raw.partition(b'!')[0].strip()
        if not data:
            continue
        if data.lower() in (b'[end]', b'[noise data]'):
            break
        words = data.split()
        if total is not None and total % 2:
            scan.errors.append('首频点含未配对标量且后面仍有数据，边界不明。')
            break
        if total is not None and len(words) % 2 and _number(words[0]):
            break  # Subsequent points are not part of the first-point check.
        if not all(_number(w) for w in words):
            scan.errors.append('首频点附近出现非数值或未知结构，无法确定数据边界。')
            break
        total = len(words) - 1 if total is None else total + len(words)
        scan.first_values = total
        if n and total > 2*expected:
            scan.errors.append(f'{scan.matrix} 首频点预期 {2*expected} 个标量，已见 {total} 个，超出布局。')
            break
    else:
        eof = True
    if scan.errors or total is None or not n:
        scan.first_status = 'invalid'
    elif total == 2*expected:
        scan.first_status = 'verified'
    elif eof:
        scan.first_status = 'truncated'
        scan.notes.append(f'文件末尾首点截断：预期 {2*expected} 个标量，实有 {total} 个；只可转换抬头，不补数。')
    else:
        scan.first_status = 'invalid'
        scan.errors.append(f'首频点已结束，预期 {2*expected} 个标量，实有 {total} 个。')


def _cadence(scan, comments, markers):
    if len(markers) != 1:
        scan.errors.append('Cadence 来源标记缺失或重复，无法确定唯一主表。')
        return
    marker, = markers
    scan.source_lines.add(marker)
    for i in range(marker + 1, len(scan.header)):
        name = comments.get(i, '')
        if (not name or name.startswith(('.', '"')) or re.match(
                r'(?:Port\s+[0-9]+\s*=|GNDNET\b|NETSLIST\b|Layout Workbench Version:|Computer Host Name:|TouchstoneFormatFlag\s*=)', name, re.I)):
            break
        if '::' not in name and not re.fullmatch(r'[0-9]+', name):
            break
        k = len(scan.names) + 1
        left, _, _net = name.partition('::')
        if name != str(k) and (name.count('::') != 1 or not re.sub(r'^(?:Port[0-9]+_)+', '', left).strip()):
            scan.errors.append(f'第 {i+1} 行 Cadence 主表记录无效。')
        scan.names.append(name)
        scan.table_lines.append(i)
        scan.source_lines.add(i)
    if not scan.names or (scan.count and len(scan.names) != scan.count):
        scan.errors.append(f'Cadence 主表 {len(scan.names)} 条，后缀 {scan.count or "未知"}。')
    in_diff = False
    for i, raw in enumerate(scan.header):
        text = comments.get(i)
        if text in ('.DiffChannels', '.EndDiffChannels'):
            scan.source_lines.add(i)
            start = text == '.DiffChannels'
            if start == in_diff:
                scan.errors.append(f'第 {i+1} 行差分段起止标记不匹配。')
            in_diff = start
        elif in_diff:
            scan.source_lines.add(i)
            scan.diff_lines.append(i)
            fields = re.findall(r'"([^"]+)"', text or '')
            valid = re.fullmatch(r'"[^"]+"(?:\s+"[^"]+"){10}', text or '')
            if valid:
                for p in range(4):
                    idx = _uint(fields[7+p])
                    if (not 0 <= idx < len(scan.names) or fields[3+p] != scan.names[idx]
                            or fields[3+p].partition('::')[2] != fields[1+p%2]):
                        valid = False
                        break
            if not valid:
                scan.errors.append(f'第 {i+1} 行差分字段、网名、完整名或零基索引不可绑定。')
        elif text and re.match(r'\.(?:End)?DiffChannels\b', text, re.I):
            scan.errors.append(f'第 {i+1} 行差分段标记无效。')
        elif text and re.match(r'(?:Port\s+[0-9]+\s*=|GNDNET\b|NETSLIST\b)', text, re.I):
            scan.source_lines.add(i)
    if in_diff:
        scan.errors.append('差分段缺少结束标记。')


def _ads(scan, comments, declarations, freq, representation):
    if len(declarations) != 1 or len(freq) != 1:
        scan.errors.append('ADS 网络声明或 freq 列头缺失或重复。')
        return
    di, = declarations
    fi, = freq
    declaration = re.fullmatch(r'([0-9]+)\s+Port Network Data from\s+(.+?)\s+block', comments[di], re.I)
    if not declaration or di >= fi:
        scan.errors.append('ADS 网络声明无效或晚于列头。')
        return
    n = _uint(declaration[1])
    scan.source_lines.update((di, fi))
    if n <= 0 or (scan.count and n != scan.count):
        scan.errors.append(f'ADS 声明 {n} 与后缀 {scan.count or "未知"} 不符。')
        return
    if representation != b'ma':
        scan.errors.append('ADS 仅有 MA 列对的可靠规则，不能确认布局。')
        return
    labels = comments[fi].lower().split()[1:]
    for i in range(fi+1, len(scan.header)):
        text = comments.get(i, '').lower()
        if not re.match(r'(?:mag|ang)s', text):
            break
        labels.extend(text.split())
        scan.source_lines.add(i)
    pairs = []
    if len(labels) % 2:
        scan.errors.append('ADS 列标签未成对。')
        return
    for a, b in zip(labels[::2], labels[1::2]):
        m = re.fullmatch(r'mags([1-9][0-9]*)', a)
        if not m or b != 'angs' + m[1] or len(m[1]) > 2*len(str(n)):
            scan.errors.append(f'ADS 列对不匹配或越界：{a} {b}。')
            return
        digits = m[1]
        candidates = [(int(digits[:k]), int(digits[k:])) for k in range(1,len(digits))
                      if digits[k] != '0' and max(int(digits[:k]), int(digits[k:])) <= n]
        if len(candidates) != 1:
            scan.errors.append(f'ADS 下标 {digits} 越界或含歧义。')
            return
        pairs.append(candidates[0])
    expected = n*n if scan.matrix == 'full' else n*(n+1)//2
    if len(pairs) != expected or len(set(pairs)) != expected or any(
            (scan.matrix == 'upper' and i > j) or (scan.matrix == 'lower' and i < j) for i,j in pairs):
        scan.errors.append(f'ADS {scan.matrix} 预期 {expected} 个唯一列对，实有 {len(pairs)} 个；请核对列范围、重复和遗漏。')
        return
    if n == 2 and scan.matrix == 'full' and scan.order == '21_12':
        order = sorted(pairs, key=lambda pair: pair[::-1])
    elif n == 1 or (n in (2,4) and scan.matrix == 'full'):
        order = sorted(pairs)
    else:
        order = None
    if order is not None and order != pairs:
        scan.errors.append('ADS 列对齐全，但顺序与已知布局或声明不同。')
    else:
        scan.notes.append('ADS 列对齐全；' + ('预期列序未经独立确认。' if order is None else '列头顺序符合已知布局。'))
    for i, text in comments.items():
        if re.fullmatch(r'Created\s+(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+\w+\s+\d+\s+\d+:\d+:\d+\s+\d{4}', text, re.I):
            scan.source_lines.add(i)
        if re.match(r'(?:mag|ang)s\d', text, re.I) and i not in scan.source_lines:
            scan.errors.append(f'第 {i+1} 行 ADS 列标签不在列头区域内。')


def _ansys(scan, comments, rows, exports, terminals):
    mapping = {}
    if len(exports) > 1 or len(terminals) > 1:
        scan.errors.append('重复的 Ansys 来源或终端标记，可能存在文件粘连。')
    scan.source_lines.update(exports + terminals + rows)
    for i in exports:
        tags = []
        for j in range(i+1,len(scan.header)):
            m = re.fullmatch(r'(File|Generated|Design|Project|Setup|Solution)\s*:(.*)', comments.get(j,''), re.I)
            if not m:
                break
            scan.source_lines.add(j)
            tags.append(m[1].lower())
        if tags != 'file generated design project setup solution'.split():
            scan.notes.append('Ansys 导出元数据标签不全、重复或顺序与样例不同。')
    for i in rows:
        m = re.fullmatch(r'Port\[([0-9]+)\]\s*=\s*(.+)', comments[i], re.I)
        k = _uint(m[1]) if m else -1
        if k <= 0 or (scan.count and k > scan.count) or k in mapping:
            scan.errors.append(f'第 {i+1} 行 Ansys 映射空名、编号无效、重复或越界。')
        else:
            mapping[k] = m[2]
            if '::' in m[2]:
                scan.errors.append(f'第 {i+1} 行 Ansys 名称含目标分隔符 ::，不能自动转换。')
    if not mapping or sorted(mapping) != list(range(1,len(mapping)+1)) or (scan.count and len(mapping) != scan.count):
        scan.errors.append(f'Ansys 映射不完整：有效编号 {len(mapping)} 个，后缀 {scan.count or "未知"}。')
    else:
        scan.names = [mapping[k] for k in sorted(mapping)]


def _vendor(scan, representation):
    comments = {}
    for i, raw in enumerate(scan.header):
        if raw.lstrip().startswith(b'!'):
            try:
                comments[i] = raw.strip()[1:].strip().decode('utf8')
            except UnicodeDecodeError:
                scan.errors.append(f'第 {i+1} 行注释不是 UTF-8，不能安全转换。')
    def matching(pattern):
        return [i for i,t in comments.items() if re.match(pattern, t, re.I)]
    markers = matching(r'Generated from:')
    cad = markers or matching(r'\.(?:End)?DiffChannels\b|Layout Workbench Version:|TouchstoneFormatFlag\s*=')
    rows = matching(r'Port\s*\[')
    exports = matching(r'Touchstone file exported from\s+(?:HFSS|Ansys|Circuit)\b')
    terminals = matching(r'Terminal data exported\s*$')
    declarations = matching(r'\S+\s+Port\s+Network\s+Data\s+from\b')
    freq = matching(r'freq(?:\s|$)')
    ads = declarations or matching(r'(?:freq\s+)?(?:mag|ang)s[0-9]')
    sources = [v for v,flag in [('cadence',cad), ('ansys',rows or exports or terminals), ('ads',ads)] if flag]
    if not sources:
        if matching(r'Port\s+[0-9]+\s*='):
            scan.errors.append('有端点辅助记录但无可确认的主表，不能按无名称文件转换。')
        scan.notes.append('未识别厂商端口表；后缀仅表示数字端口，物理名称未知。')
        return
    scan.vendor = sources[0]
    if len(sources) > 1:
        scan.errors.append('厂商声明混杂：' + '、'.join(sources) + '。')
        return
    if scan.vendor == 'cadence':
        _cadence(scan, comments, markers)
    elif scan.vendor == 'ansys':
        _ansys(scan, comments, rows, exports, terminals)
    else:
        _ads(scan, comments, declarations, freq, representation)


def scan_file(path, *, read_matrix=False, progress=None):
    """Return a snapshot; nonempty errors forbid writing even if some evidence is valid."""
    path = Path(path)
    suffix = re.fullmatch(r'\.s([0-9]+)p', path.suffix, re.I)
    n = max(0, _uint(suffix[1])) if suffix else 0
    with path.open('rb') as src:
        scan = Scan(_stamp(src), n)
        if not n:
            scan.errors.append('无有效的正整数 .sNp 后缀。')
        if src.peek(3).startswith(codecs.BOM_UTF8):
            scan.bom = src.read(3)
        meta = {}
        options = set()
        next_report = 65536
        def report(pos):
            nonlocal next_report
            if progress and pos >= next_report:
                progress(f'已扫描 {pos // 1024:,} KiB')
                next_report = pos + 262144
        while True:
            pos = src.tell()
            report(pos)
            scan.offset = pos
            first = _leading(src)
            if not first and src.tell() == pos:
                scan.first_status = 'absent'
                break
            if first and first not in (b'!', b'#', b'[', b'\r', b'\n'):
                if not _frequency_prefix(src) or (meta and b'network data' not in meta):
                    scan.errors.append('无法确定首个网络频点起点。')
                    scan.first_status = 'invalid'
                else:
                    scan.has_data = True
                    if read_matrix:
                        src.seek(pos)
                        _first(src, scan, n or meta.get(b'number of ports', 0), report)
                break
            src.seek(pos)
            raw = src.readline()
            data = raw.partition(b'!')[0].strip()
            try:
                if data.startswith(b'#'):
                    options.add(_option(data))
                elif data.startswith(b'['):
                    if _keyword(data, meta, scan) in (b'end', b'noise data'):
                        scan.first_status = 'absent'
                        break  # Retain the whole non-network tail at offset.
                elif data:
                    raise ValueError('无法确认抬头行或数据边界。')
            except (ValueError, InvalidOperation) as exc:
                scan.errors.append(f'第 {len(scan.header)+1} 行：{exc}')
            scan.header.append(raw)
        if not options:
            scan.errors.append('缺少有效的 S 参数选项行。')
        elif len(options) > 1:
            scan.errors.append('Touchstone 选项行的单位、表示法或参考阻抗冲突。')
        if b'reference' in meta and n and len(meta[b'reference']) != n:
            scan.errors.append('[Reference] 参考阻抗个数与后缀不符。')
        if _stamp(src) != scan.stamp:
            scan.errors.append('扫描期间文件已变化，请重新选择。')
    _vendor(scan, next(iter(options))[1] if len(options) == 1 else None)
    if scan.first_status == 'verified' and not scan.errors and (scan.vendor != 'generic' or meta.get(b'number of ports') == n):
        scan.notes.append(f'已确认 {n} 端口（首频点核验）。')
    if scan.first_status == 'absent':
        scan.notes.append('无首个网络频点，未核验数据；仅处理抬头。')
    elif scan.first_status == 'unchecked':
        scan.notes.append('仅读取抬头，未核验频点。')
    scan.numeric_confirmed = (not scan.errors and bool(n) and (scan.vendor == 'ads' or (
        scan.vendor == 'generic' and (meta.get(b'number of ports') == n or scan.first_status == 'verified'))))
    if n:
        expected = n*n if scan.matrix == 'full' else n*(n+1)//2
        actual = '未核验' if scan.first_values is None else f'{scan.first_values//2}' + ('（另有未配对标量）' if scan.first_values % 2 else '')
        evidence = f'{scan.vendor} 表 {len(scan.names)} 条' if scan.vendor in ('cadence','ansys') else ('ADS 网络声明及列头' if scan.vendor == 'ads' else '无厂商端口表')
        if b'number of ports' in meta:
            evidence += f'；[Number of Ports] {meta[b"number of ports"]}'
        scan.notes.insert(0, f'后缀 {n}；{evidence}；{scan.matrix} 首点复数预期 {expected}，实有 {actual}。')
    return scan
