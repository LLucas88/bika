"""Read-only P0 audit. Run with bundled Python/openpyxl; never uploads data."""
import argparse
import collections
import hashlib
import json
from pathlib import Path

import openpyxl


def audit(source):
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    workbook = openpyxl.load_workbook(source, read_only=True, data_only=False)
    sheets = []
    formulas = errors = 0
    for sheet in workbook:
        rows = list(sheet.rows)
        headers = [c.value for c in rows[0]]
        fields = []
        for index, header in enumerate(headers):
            cells = [row[index] for row in rows[1:]]
            fields.append({
                'column': index + 1, 'header': header,
                'types': dict(collections.Counter(type(c.value).__name__ for c in cells)),
                'missing_markers': sum(c.value in (None, '', '-') for c in cells),
                'formats': sorted({c.number_format or 'General' for c in cells}),
            })
        formulas += sum(c.data_type == 'f' for row in rows for c in row)
        errors += sum(c.data_type == 'e' for row in rows for c in row)
        duplicates = [h for h, n in collections.Counter(headers).items() if n > 1 and h]
        sheets.append({'sheet': sheet.title, 'data_rows': len(rows)-1,
                       'duplicate_headers': duplicates, 'fields': fields})
    overview = list(workbook['采集总览'].values)
    checks = []
    def check(name, passed):
        checks.append({'check': name, 'result': 'PASS' if passed else 'FAIL'})
    index = next(i for i, r in enumerate(overview) if r[0] == '序号')
    records = [r for r in overview[index+1:] if isinstance(r[0], int)]
    check('overview_sheet_inventory', len(records) == len(sheets)-1)
    check('overview_row_counts', all(workbook[r[9]].max_row-1 == r[5] for r in records))
    check('no_excel_error_cells', errors == 0)
    rows = list(workbook['CRM-品牌近60天日维度'].values)[1:]
    keys = [(str(r[0]), str(r[1]).replace(',', '')) for r in rows]
    check('crm_candidate_key_unique_in_sample', len(keys) == len(set(keys)))
    check('crm_observed_brand_id', {k[1] for k in keys} == {'9000003'})
    check('crm_calendar_dates', all(len(k[0]) == 8 and k[0].isdigit() for k in keys))
    check('source_unchanged', before == hashlib.sha256(source.read_bytes()).hexdigest())
    result = {'sha256': before, 'sheet_count': len(sheets),
              'business_rows': sum(s['data_rows'] for s in sheets[1:]),
              'formula_cells': formulas, 'error_cells': errors,
              'crm_dates': {'count': len(keys), 'min': min(k[0] for k in keys),
                            'max': max(k[0] for k in keys)},
              'overview_warnings': [{'sheet': r[9], 'freshness': r[7], 'note': r[10]}
                                    for r in records if r[7] != '已取得最新' or '未按规则' in str(r[10])],
              'checks': checks, 'sheets': sheets}
    workbook.close()
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.source)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('sha256', 'sheet_count', 'business_rows', 'checks')}, ensure_ascii=False))
    raise SystemExit(any(c['result'] == 'FAIL' for c in result['checks']))
