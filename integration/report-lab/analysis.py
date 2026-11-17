"""Versioned source-observation analytics. Never aggregates source ratios or grains."""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

VERSION = 'source-observation-v1'


def source_date(raw):
    """Source calendar date; never shift timezone or change the stored text."""
    value = str(raw or '')
    try:
        if re.fullmatch(r'\d{6}(\d{2})?', value):
            return date(int(value[:4]), int(value[4:6]), int(value[6:8]) if len(value) == 8 else 1)
        if re.fullmatch(r'\d{4}[-/]\d{2}[-/]\d{2}', value):
            return date.fromisoformat(value.replace('/', '-'))
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d{1,6})?', value):
            return datetime.fromisoformat(value).date()
    except ValueError:
        pass
    return None


def depth(name):
    if 'TOP30' in name or '人群价格带' in name:
        return 3
    return 2 if name.startswith('TRUST2') or '人群时段' in name or '人群画像' in name else 1


def number(cell):
    if cell.get('type') != 'n' or cell.get('value') is None:
        return None
    try:
        value = Decimal(cell['value'])
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def catalog(sheet):
    count = sheet.get('header_rows', depth(sheet['name']))
    if count not in (1, 2, 3):
        raise ValueError('INVALID_HEADER_DEPTH')
    headers = [list(r['cells']) for r in sheet['rows'][:count]]
    # Expand merged header labels only, never data values.
    def col(s):
        value = 0
        for c in s:
            value = value * 26 + ord(c) - 64
        return value - 1
    for merge in sheet.get('merges', []):
        match = re.fullmatch(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', merge)
        if not match:
            continue
        left, top, right, bottom = match.groups()
        top, bottom = int(top)-1, int(bottom)-1
        if top >= len(headers):
            continue
        for y in range(top, min(bottom+1, len(headers))):
            for x in range(col(left), min(col(right)+1, len(headers[y]))):
                headers[y][x] = headers[top][col(left)]
    fields = []
    for i in range(len(sheet['headers'])):
        parts = list(dict.fromkeys(r[i].get('value') for r in headers if r[i].get('value')))
        label = ' / '.join(parts) or f'列 {i+1}'
        values = [r['cells'][i] for r in sheet['rows'][count:]]
        identifier = re.search(r'ID|编号|日期|月份|^排名$|^序号$', label, re.I)
        metric = not identifier and any(number(c) is not None for c in values)
        fields.append({'index': i, 'label': label, 'kind': 'metric' if metric else 'dimension',
                       'unit': 'source_field', 'aggregation': 'none'})
    return {'version': VERSION, 'header_rows': count, 'fields': fields,
            'metrics': [f for f in fields if f['kind'] == 'metric'],
            'dimensions': [f for f in fields if f['kind'] == 'dimension']}


def analyze(sheet, dimension, metric, *, date_from=None, date_to=None, order='source', limit=1000):
    info = catalog(sheet)
    if dimension not in {f['index'] for f in info['dimensions']} or metric not in {f['index'] for f in info['metrics']}:
        raise ValueError('FIELD_NOT_APPROVED')
    if order not in {'source', 'value_desc', 'value_asc'} or not 1 <= limit <= 1000:
        raise ValueError('QUERY_LIMIT')
    lo, hi = date.fromisoformat(date_from) if date_from else None, date.fromisoformat(date_to) if date_to else None
    if lo and hi and lo > hi:
        raise ValueError('DATE_RANGE')
    date_field = next((f['index'] for f in info['dimensions'] if re.search(r'日期|月份', f['label'])), None)
    if (lo or hi) and date_field is None:
        raise ValueError('DATE_FIELD_UNAVAILABLE')
    points = []
    if sheet['status'] != 'source_failed':
        for row in sheet['rows'][info['header_rows']:]:
            if lo or hi:
                raw = row['cells'][date_field]['value'] or ''
                day = source_date(raw)
                if day is None:
                    continue
                if (lo and day < lo) or (hi and day > hi):
                    continue
            value = number(row['cells'][metric])
            points.append({'label': row['cells'][dimension]['value'] or '源空值',
                           'value': str(value) if value is not None else None,
                           'row_number': row['row_number'],
                           'dimensions': {f['label']: row['cells'][f['index']]['value'] for f in info['dimensions']}})
    if order != 'source':
        points.sort(key=lambda p: (p['value'] is None, (Decimal(p['value']) if order == 'value_asc' else -Decimal(p['value'])) if p['value'] is not None else 0))
    duplicate_labels = len({p['label'] for p in points}) != len(points)
    return {'version': VERSION, 'source': sheet['name'], 'aggregation': 'none',
            'status': 'source_failed' if sheet['status'] == 'source_failed' else ('available' if points else 'empty'),
            'metric': info['fields'][metric], 'dimension': info['fields'][dimension],
            'points': points[:limit], 'total': len(points), 'truncated': len(points) > limit,
            'duplicate_labels': duplicate_labels,
            'comparison': {'status': 'unavailable', 'reason': '尚未确认完整可比周期，不自动计算同比环比'},
            'test_only': True}
