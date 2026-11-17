"""Fail-closed contract for all approved report tables; immutable raw snapshots."""
import json
import re
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from crm_parser import Reject
from brand_scope import approved_scope


WIND_HEADERS = ['用户类型_品牌名', '用户类型_商品名',
    '会员_单商品平均用户实付', '会员_单商品平均平补', '会员_单商品平均商补', '会员_订单量',
    '新客_单商品平均用户实付', '新客_单商品平均平补', '新客_单商品平均商补', '新客_订单量',
    '老客_单商品平均用户实付', '老客_单商品平均平补', '老客_单商品平均商补', '老客_订单量']
WIND_FIELD_GUIDS = ['mmrixefme_eo0m6n', 'mmrixej3g_8fz6xw', 'mmrixdx8q_tsnsfy', '__pivotsigma__',
                    'mmrixe1ue_o5g8en', 'mmrixui49_sin05l', 'mmrixfr97_nbgnr6', 'mmrixf0km_h8kvqw']
WIND_PROVENANCE = {'kind': 'verified_report_contract', 'contract_id': 'wind-14-20261106',
    'source_headers_returned': False, 'notice': '字段来自已核验报表结构，本次源响应未返回表头'}


def verified_headerless_wind(d, contract, brand_name, empty_verified):
    """User-approved 2026-11-07 exception, never a synthetic source column list."""
    p = d['empty_query_proof']
    provenance = d['schema_provenance']
    if (empty_verified is not True or brand_name != '演示品牌乙'
            or (d['section'], d['tab'], d['title']) != ('货品洞察', '货品风向标', '品牌/时段维度TOP50货品高笔单经营MTD数据')
            or contract['sheet_name'] != '货品-货品风向标-TOP50货品经营MTD'
            or d['headers'] != WIND_HEADERS or contract.get('api_headers', contract['headers']) != WIND_HEADERS
            or provenance != WIND_PROVENANCE or provenance['source_headers_returned'] is not False
            or d['sourceColumns'] != [] or d['rows'] != [] or d['rowMetadata'] != []
            or type(d['sourceTotal']) is not int or d['sourceTotal'] != 0 or d.get('slices', []) != []
            or d.get('dimensionColumnCount', 0) != 0
            or d['cardId'] != 'mmrixdp46_3hllcb' or p['widget_id'] != d['cardId']
            or type(p['dataset_id']) is not int or p['dataset_id'] != 90000004
            or p['field_guids'] != WIND_FIELD_GUIDS or p['date_mode'] != 'explicit_selection'
            or not isinstance(p['selected_date'], str) or not re.fullmatch(r'[0-9]{6}', p['selected_date'])):
        raise ValueError()
    # strptime rejects invalid month/year even when UI and request match each other.
    datetime.strptime(p['selected_date'], '%Y%m')
    return True


def verified_empty(d, captured_at, brand_name):
    p=d['empty_query_proof']
    if (type(p['version']) is not int or p['version']!=1 or p['brand']!=brand_name
            or p['source_response_success'] is not True or p['source_visibility'] is not True
            or type(p['source_count']) is not int or p['source_count']!=0
            or d.get('source_empty') is not True or d['rows'] or d['rowMetadata'] or d['sourceTotal']!=0):
        raise ValueError()
    queried=datetime.fromisoformat(p['query_started_at'].replace('Z','+00:00'))
    captured=datetime.fromisoformat(captured_at.replace('Z','+00:00'))
    if queried.utcoffset() is None or not timedelta(0)<=captured-queried<=timedelta(hours=2):
        raise ValueError()
    selection=d.get('latestDateSelection')
    if p['date_mode']=='explicit_selection':
        if not selection or selection.get('status') not in ('selected','already_latest') or not p['selected_date'] or selection.get('selectedDate')!=p['selected_date']:
            raise ValueError()
    elif p['date_mode']!='source_report_default' or selection is not None or p['selected_date'] is not None:
        raise ValueError()
    return True


def verified_precision(d, captured_at, brand_name='演示品牌丙'):
    """A single approved source schema may be empty; never generalize to other tables."""
    if (type(d.get('source_schema_version')) is not int or d['source_schema_version'] != 2 or d['section'] != '会员营销活动'
            or d['tab'] != '精准营销' or d['title'] != '精准营销'):
        raise ValueError()
    p = d['source_query_proof']
    if (type(p['version']) is not int or p['version'] != 1 or p['brand'] != brand_name or p['filter_header'] != '发券日期'
            or p['source_response_success'] is not True or p['source_visibility'] is not True):
        raise ValueError()
    queried = datetime.fromisoformat(p['query_started_at'].replace('Z', '+00:00'))
    captured = datetime.fromisoformat(captured_at.replace('Z', '+00:00'))
    if queried.utcoffset() is None or not timedelta(0) <= captured - queried <= timedelta(hours=2):
        raise ValueError()
    end = queried.astimezone(timezone(timedelta(hours=8))).date() - timedelta(days=1)
    if date.fromisoformat(p['date_end']) != end or date.fromisoformat(p['date_start']) != end - timedelta(days=364):
        raise ValueError()
    selection = d['latestDateSelection']
    if (selection['status'] != 'selected' or selection['presetText'] != '过去365天'
            or selection['selectedDate'] != p['date_start'].replace('-', '') + '~' + p['date_end'].replace('-', '')
            or '发券日期' not in selection['label'] or selection.get('reason', '')):
        raise ValueError()
    if type(d.get('source_empty')) is not bool or d['source_empty'] != (len(d['rows']) == 0):
        raise ValueError()
    return True


def parse_api_all(blob, brand_id, brand_name):
    try:
        scope = approved_scope(brand_id, brand_name)
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError()
                result[key] = value
            return result

        x = json.loads(blob, object_pairs_hook=unique,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if set(x) != {'schema_version', 'test_only', 'brand_name', 'captured_at', 'datasets'}:
            raise ValueError()
        if (type(x['schema_version']) is not int or x['schema_version'] != 1
                or x['test_only'] is not True or x['brand_name'] != brand_name):
            raise ValueError()
        if datetime.fromisoformat(x['captured_at'].replace('Z', '+00:00')).utcoffset() is None:
            raise ValueError()
        contract = json.loads(Path(__file__).with_name('quark-all-contract.json').read_text(encoding='utf-8'))['tables']
        expected = {(*[t[k] for k in ('section', 'tab', 'title')], tuple(t.get('api_headers', t['headers']))): t for t in contract}
        for t in contract:
            for variant in t.get('source_variants', []):
                alternative = {**t, **variant, 'api_headers': variant.get('api_headers', variant['headers'])}
                key = (*[alternative[k] for k in ('section', 'tab', 'title')], tuple(alternative['api_headers']))
                if key in expected:
                    raise ValueError()
                expected[key] = alternative
            if 'legacy_headers' in t:
                old = {**t, 'headers': t['legacy_headers'], 'api_headers': t.get('legacy_api_headers', t['legacy_headers']), 'source_schema_version': 1}
                expected[(*[t[k] for k in ('section', 'tab', 'title')], tuple(old['api_headers']))] = old
        if len(x['datasets']) != len(contract):
            raise ValueError()
        seen, sheets = set(), []
        for d in x['datasets']:
            key = (*[d[k] for k in ('section', 'tab', 'title')], tuple(d['headers']))
            if key not in expected:
                raise ValueError()
            t = expected[key]
            if t['sheet_name'] in seen:
                raise ValueError()
            seen.add(t['sheet_name'])
            if d.get('status') == 'unavailable':
                from partial_category import missing_sheet
                if 'failure_evidence' in d:
                    from partial_failures import failed_sheet
                    sheets.append(failed_sheet(d,t,brand_id,brand_name,x['captured_at']))
                else:
                    sheets.append(missing_sheet(d, t, brand_id, brand_name))
                continue
            precision_v2 = t.get('source_schema_version') == 2
            empty_verified = False
            if precision_v2:
                verified_precision(d, x['captured_at'], brand_name)
            elif d.get('source_schema_version', 1) != 1:
                raise ValueError()
            elif 'empty_query_proof' in d or d.get('source_empty') is True:
                empty_verified = verified_empty(d, x['captured_at'], brand_name)
            headerless_verified = False
            if 'schema_provenance' in d:
                headerless_verified = verified_headerless_wind(d, t, brand_name, empty_verified)
            if (d['headers'] != t.get('api_headers', t['headers'])
                    or d['extractionMethod'] != 'quark_api' or d['precision'] != 'source_unchanged'
                    or d['status'] != 'complete' or d.get('failureReason', '')):
                raise ValueError()
            rows, columns = d['rows'], d['sourceColumns']
            metadata = d['rowMetadata']
            if (len(metadata) != len(rows) or any(set(m) != {'total'} or type(m['total']) is not bool for m in metadata)
                    or d['sourceTotal'] != sum(not m['total'] for m in metadata)):
                raise ValueError()
            extra = d.get('dimensionColumnCount', 0)
            if (type(extra) is not int or extra not in (0, 1)
                    or extra and d['headers'][:extra] != ['筛选竞对品牌']
                    or not headerless_verified and len(columns) + extra != len(d['headers'])):
                raise ValueError()
            for c in columns:
                if not c['cells'] or not any(c['cells']) or any((not c.get('total')) if v is None else v['props'].get('hasPermission') is not True for v in c['cells']):
                    raise ValueError()
            measure = next((c for c in columns if c.get('axis') != 'row' and not c.get('total')), None)
            prefix = '_'.join(v['props']['label'] for v in measure['cells'][:-1]) if measure else ''
            def label(v):
                return str(v['value']) if v.get('value') is not None else v['props']['label']
            source_headers = []
            for c in columns:
                if c.get('axis') == 'row':
                    name = '_'.join(v for v in (prefix, c['cells'][0]['props']['label']) if v)
                elif c.get('total'):
                    name = '_'.join(['总计'] + [label(v) for v in c['cells'] if v])
                else:
                    name = '_'.join(label(v) for v in c['cells'])
                source_headers.append(name)
            if not headerless_verified and source_headers != d['headers'][extra:]:
                raise ValueError()
            if (type(d['total']) is not int or d['total'] != len(rows)
                    or not (0 if precision_v2 or empty_verified else 1) <= len(rows) <= 100000):
                raise ValueError()
            if any(s['status'] not in ('complete', 'empty') or s['total'] != s['rows'] or s['status'] == 'empty' and s['rows'] != 0 for s in d.get('slices', [])):
                raise ValueError()
            if d['tab'] == '竞对运营效率':
                coverage = d['competitorCoverage']
                available, processed = coverage['available'], coverage['processed']
                if (not available or len(set(available)) != len(available) or available != processed
                        or [s['dimensions'][0] for s in d['slices']] != processed
                        or set(coverage['empty']) != {s['dimensions'][0] for s in d['slices'] if s['status'] == 'empty'}):
                    raise ValueError()
            for row in rows:
                if len(row) != len(d['headers']) or any(v is not None and (not isinstance(v, str) or len(v) > 10000) for v in row):
                    raise ValueError()
            comparative = d['tab'] == '竞对运营效率' or d['title'].startswith('品类环比-TOP30品牌-具体值已脱敏')
            if not comparative:
                name_columns = [i for i, h in enumerate(d['headers']) if h in ('品牌名', '饿品牌名') or h.endswith('_品牌名')]
                id_columns = [i for i, h in enumerate(d['headers']) if h in ('品牌ID', '饿品牌ID', 'CRM品牌ID') or h.endswith('_品牌ID')]
                for row, meta in zip(rows, metadata):
                    if meta['total']:
                        continue
                    if any(row[i] not in scope['source_names'] for i in name_columns) or any(row[i] not in scope['ids'] for i in id_columns):
                        raise ValueError()
                    if precision_v2:
                        # Both source IDs were approved for this tenant. The current
                        # Eleme report uses its full source name; preserve it verbatim.
                        pair = (row[d['headers'].index('品牌id')], row[d['headers'].index('饿了么品牌名称')])
                        if pair[0] not in scope['ids'] or pair[1] not in scope['source_names']:
                            raise ValueError()
                        issued = datetime.fromisoformat(row[d['headers'].index('发券日期')]).date()
                        proof = d['source_query_proof']
                        if not date.fromisoformat(proof['date_start']) <= issued <= date.fromisoformat(proof['date_end']):
                            raise ValueError()
            sheets.append({'name': t['sheet_name'], 'metadata': False, 'merges': [],
                'headers': {'names': d['headers'], 'display_names': t['headers'],
                            'source_columns': columns, 'dimension_column_count': extra,
                            'filters': d.get('filters', []), 'slices': d.get('slices', []),
                            'row_metadata': metadata, 'source_total': d['sourceTotal'],
                            'competitor_coverage': d.get('competitorCoverage'),
                            'date_selection': d.get('latestDateSelection'), 'precision': 'source_unchanged'},
                'rows': [{'row_number': i + 2, 'cells': [{'v': v} for v in row]} for i, row in enumerate(rows)]})
            if precision_v2:
                sheets[-1]['headers'].update(source_schema_version=2, source_empty=d['source_empty'], source_query_proof=d['source_query_proof'])
            if t.get('contract_variant'):
                sheets[-1]['headers'].update(contract_variant=t['contract_variant'], source_title=d['title'])
            if empty_verified:
                sheets[-1]['headers'].update(source_empty=True, empty_query_proof=d['empty_query_proof'])
            if headerless_verified:
                sheets[-1]['headers']['schema_provenance'] = d['schema_provenance']
        if all(s['headers'].get('collection_status')=='unavailable' for s in sheets):raise ValueError('no_available_tables')
        from partial_category import verify_missing_category
        verify_missing_category(sheets, scope['source_names'])
        return sheets
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError):
        raise Reject('invalid_api_all_contract') from None
