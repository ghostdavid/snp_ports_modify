"""Conservative name decoding: underscores alone are not a physical mapping."""
import re

_PREFIX = re.compile(r'(?:Port[0-9]+_)+')


def component_pattern(text):
    fields = {s.strip() for s in re.split('[,，]', text) if s.strip()}
    if fields:
        choices = '|'.join(re.escape(s) for s in sorted(fields, key=len, reverse=True))
        return re.compile(f'(?:{choices})(?=_|$)', re.IGNORECASE)


def _decode(name, index, mapping, components=None):
    if name.count('::') != 1 or ':::' in name or not name.partition('::')[0].strip():
        raise ValueError(f'第 {index} 条主表名称的 :: 分隔不明确：{name}')
    left, net = name.split('::')
    if left == f'Port{index}' and not net:
        return 'placeholder', '', '', net
    prefix = _PREFIX.match(left)
    body = left[prefix.end():] if prefix else left
    if not body.strip():
        raise ValueError(f'第 {index} 条编号前缀后没有名称：{name}')
    if components and (match := components.match(body)):
        return 'mapped', match[0], body[match.end()+1:], net
    pairs = mapping.get(body, ())
    if len(pairs) == 1:
        comp, pin = next(iter(pairs))
        return 'mapped', comp, pin, net
    wave = re.fullmatch(r'(WavePort_[0-9]+)_(.+)', body, re.IGNORECASE)
    if wave:
        return 'mapped', wave[1], wave[2], net
    return ('component' if prefix else 'free'), body, '', net


def sort_fields(name, index, components=None):
    if name == str(index):  # Legacy numeric main-table row.
        return '', ''
    kind, comp, _, net = _decode(name, index, {}, components)
    if kind == 'mapped':
        return comp, net
    if kind == 'component':
        # Ball coordinates belong to the pin, not the device sort key.
        device, sep, pin = comp.rpartition('_')
        if device and sep and re.fullmatch(r'[A-Za-z]{1,3}[0-9]+', pin):
            comp = device
        return comp, net
    return '', net


def _source(name):
    if '::' in name:
        raise ValueError(f'源名称含 ::，无法无歧义地转入主表：{name}')
    dotted = re.fullmatch(r'([^.:]+)\.([^.:]+)\.([^.:]+)', name)
    terminal = re.fullmatch(r'(.+)_(T[0-9]+)', name)
    colon = re.fullmatch(r'([^:]+):([^:]+)', name)
    if sum(bool(m) for m in (dotted, terminal, colon)) == 1:
        if dotted:
            return dotted.groups()
        if terminal:
            return terminal[2], '', terminal[1]
        return colon[1], '', colon[2]
    return name, '', ''


def ansys_names(names, start=1):
    fields = [_source(name) for name in names]
    mapping = {}
    for comp, pin, _ in fields:
        if pin:
            mapping.setdefault(comp + '_' + pin, set()).add((comp, pin))
    result = []
    for k, (comp, pin, net) in enumerate(fields, start):
        left = comp + '_' + pin if pin else comp
        candidate = f'{left}::{net}'
        kind, body, terminal, network = _decode(candidate, k, mapping)
        if (kind != ('mapped' if pin else 'free') or (body, terminal, network) != (comp, pin, net)
                or _PREFIX.match(left) or candidate.strip() != candidate):
            raise ValueError(f'第 {k} 个名称转入后会改变字段含义，请消歧：{names[k-start]} → {candidate}')
        result.append(candidate)
    return result
