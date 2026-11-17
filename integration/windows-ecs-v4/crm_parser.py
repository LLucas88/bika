"""Strict source-schema parser. No derived metrics, rounding, or missing-value imputation."""
import hashlib
import io
import json
import posixpath
import re
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
SHEET = 'CRM-品牌近60天日维度'
HEADERS = ['统计日期', '品牌ID', '品牌名', '净G', '订单量', '当天入会人数',
           '当天入会下单人数', '当天入会权益订单量', '当天入会开卡礼订单量',
           '当天入会特价菜订单量', '当天入会会员日订单量', '非当天入会权益订单量',
           '非当天入会开卡礼订单量', '非当天入会特价菜订单量', '非当天入会会员日订单量',
           '当天入会权益下单人数', '非当天入会权益下单人数', '当天入会净客单',
           '非当天入会净客单', '当天会员净客单', '非会员客单价', 'CRM门店客单',
           '会员订单占比', '会员净G占比', '会员月活']
N = {'m': NS}


class Reject(ValueError):
    pass


def xml(z, name):
    data = z.read(name)
    if len(data) > 40*1024*1024 or b'<!DOCTYPE' in data or b'<!ENTITY' in data:
        raise Reject('unsafe_xml')
    return ET.fromstring(data)


def parse(blob, brand_id, brand_name):
    try:
        return _parse(blob, brand_id, brand_name)
    except Reject:
        raise
    except (KeyError, ValueError, IndexError, AttributeError, TypeError, ET.ParseError, zipfile.BadZipFile, InvalidOperation):
        raise Reject('invalid_workbook') from None


def _parse(blob, brand_id, brand_name):
    if len(blob) > 50*1024*1024:
        raise Reject('file_too_large')
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or len(names) > 20000 or sum(i.file_size for i in z.infolist()) > 250*1024*1024:
            raise Reject('invalid_archive')
        strings = []
        if 'xl/sharedStrings.xml' in names:
            strings = [''.join(x.itertext()) for x in xml(z, 'xl/sharedStrings.xml')]
        relationships = {r.attrib['Id']: r.attrib['Target'] for r in xml(z, 'xl/_rels/workbook.xml.rels') if r.attrib.get('TargetMode') != 'External'}
        sheets = [s for s in xml(z, 'xl/workbook.xml').find('m:sheets', N) if s.attrib['name'] == SHEET]
        if len(sheets) != 1:
            raise Reject('sheet_missing_or_duplicate')
        target = relationships[sheets[0].attrib['{'+REL+'}id']]
        target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
        if not target.startswith('xl/'):
            raise Reject('unsafe_relationship')
        data = xml(z, target).find('m:sheetData', N)
        if data is None or not 2 <= len(data) <= 1001:
            raise Reject('row_count')
        records, seen = [], set()
        for row_index, row in enumerate(data):
            cells, types = {}, {}
            for cell in row:
                ref = re.fullmatch(r'([A-Y])([1-9][0-9]*)', cell.attrib.get('r',''))
                if not ref or ref[1] in cells or cell.find('m:f',N) is not None:
                    raise Reject('cell_layout_or_formula')
                key, kind = ref[1], cell.attrib.get('t','n')
                if kind == 'inlineStr':
                    value = ''.join(cell.find('m:is',N).itertext())
                else:
                    node = cell.find('m:v',N)
                    value = node.text if node is not None else ''
                    if kind == 's':
                        value = strings[int(value)]
                cells[key], types[key] = value, kind
            if set(cells) != set('ABCDEFGHIJKLMNOPQRSTUVWXY'):
                raise Reject('incomplete_row')
            values = [cells[chr(65+i)] for i in range(25)]
            if row_index == 0:
                if values != HEADERS:
                    raise Reject('schema_changed')
                continue
            if not re.fullmatch(r'[0-9]{8}', values[0]):
                raise Reject('invalid_day')
            day = datetime.strptime(values[0], '%Y%m%d').date().isoformat()
            raw_brand = values[1]
            if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)', raw_brand) or raw_brand.replace(',','') != brand_id or values[2] != brand_name:
                raise Reject('brand_mismatch')
            if day in seen:
                raise Reject('duplicate_day')
            seen.add(day)
            metrics = []
            for i in range(3,25):
                if types[chr(65+i)] != 'n' or len(values[i]) > 40:
                    raise Reject('invalid_number')
                v = Decimal(values[i])
                if not v.is_finite() or abs(v) > Decimal('1e18') or v.as_tuple().exponent < -30:
                    raise Reject('invalid_number')
                if (4 <= i <= 16 or i == 24) and (v != v.to_integral_value() or v < 0):
                    raise Reject('invalid_count')
                if i in (22,23) and not 0 <= v <= 1:
                    raise Reject('invalid_ratio')
                metrics.append(json.dumps(HEADERS[i],ensure_ascii=False)+':'+format(v,'f'))
            metrics_json = '{'+','.join(metrics)+'}'
            records.append({'day': day, 'metrics': metrics_json})
        return sorted(records, key=lambda r:r['day'])


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
