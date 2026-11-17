"""Approved missing-category exceptions are metadata, never successful empty queries."""
POLICY = 'xia-category-missing-20261110'
MISSING = {'T1-品类人群运营效率', 'T1-人群时段-品类维度',
 'T2-经营概览-品类环比TOP30','T2-时段下钻-品类环比TOP30','T2-城市下钻-品类环比TOP30'}
def missing_sheet(d,t,brand_id,brand_name):
    expected={'section':t['section'],'tab':t['tab'],'title':t['title'],
      'headers':t.get('api_headers',t['headers']),'status':'unavailable',
      'reason_code':'SOURCE_CATEGORY_MISSING','policy_id':POLICY,
      'schema_provenance':'approved_report_contract'}
    if brand_id!='900002' or brand_name!='演示品牌乙' or t['sheet_name'] not in MISSING or d!=expected:
        raise ValueError('unapproved_partial_table')
    return {'name':t['sheet_name'],'metadata':False,'merges':[],'rows':[],
      'headers':{'names':d['headers'],'display_names':t['headers'],
       'collection_status':'unavailable','reason_code':d['reason_code'],'policy_id':POLICY,
       'source_empty':False,'source_total':None,'source_columns':[],
       'schema_provenance':{'kind':'approved_report_contract','notice':'源品类缺失，未采集；字段来自已批准报表结构'}}}


def verify_missing_category(sheets, source_names):
    if not any(s['headers'].get('reason_code')=='SOURCE_CATEGORY_MISSING' for s in sheets):
        return
    overview=next(s for s in sheets if s['name']=='T2-经营概览-品牌汇总')
    if overview['headers'].get('collection_status')=='unavailable':raise ValueError('current_category_missing_not_verified')
    names=overview['headers']['names']
    category=names.index('分类_1.5级品类');brand=names.index('分类_品牌名')
    matched=[]
    for row,meta in zip(overview['rows'],overview['headers']['row_metadata']):
        if meta['total']:
            continue
        cells=[c['v'] for c in row['cells']]
        if cells[brand] in source_names:
            matched.append(cells[category])
    if not matched or any(v is not None and str(v).strip() for v in matched):
        raise ValueError('current_category_missing_not_verified')
