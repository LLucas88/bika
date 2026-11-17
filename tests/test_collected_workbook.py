"""XLSX/display contracts: all business sheets, precision, and literal strings."""
import sys, io, zipfile
from pathlib import Path
from xml.etree import ElementTree as E
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integration/cloud-reader'))
N={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}

def test_display_contract_rounds_only_presentation():
    from collected_workbook import display, rule_for
    name='经营-生意-月度生意'
    def show(k,v): return display(v,rule_for(name,k))
    assert show('统计月份','2026-11-01 00:00:00')=='202611'
    assert show('城市数','95.545455')=='96'
    assert show('日均营业门店数','218.129032')=='218'
    assert show('当月累计净GMV','1234567.89')=='1,234,568'
    assert show('日均净客单价','18.625')=='18.63'
    assert show('p1','0.09325')=='9.33%'
    assert show('p1',None)=='—'
    assert show('品牌名','=HYPERLINK("bad")')=='=HYPERLINK("bad")'
    assert show('统计月份','2026-02-30 00:00:00')=='2026-02-30 00:00:00'

def test_xlsx_complete_literal_and_numeric_cells_without_charts_or_formulas():
    from collected_workbook import workbook
    docs=[dict(name='经营-生意-月度生意',status='available',headers=['品牌名','统计月份','当月累计净GMV','p1'],
      rows=[{'cells':[]}] + [{'cells':[{'value':v} for v in ['=unsafe','2026-11-01 00:00:00','1234567.89','0.09325']]} for _ in range(503)])]
    data=workbook(docs)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not any('chart' in n or 'externalLink' in n for n in z.namelist())
        root=E.fromstring(z.read('xl/worksheets/sheet1.xml'))
        assert len(root.findall('s:sheetData/s:row',N))==504
        assert not root.findall('.//s:f',N)
        assert root.find('.//s:c[@r="A2"]',N).get('t')=='inlineStr'
        assert root.find('.//s:c[@r="C2"]/s:v',N).text=='1234567.89'
        assert root.find('.//s:c[@r="B2"]/s:is/s:t',N).text=='202611'
        assert root.find('s:autoFilter',N) is None
        assert not any('/tables/' in n or '/drawings/' in n for n in z.namelist())
        styles=E.fromstring(z.read('xl/styles.xml'))
        for xf in styles.findall('s:cellXfs/s:xf',N):
            assert xf.get('fillId')=='0' and xf.get('fontId')=='0' and xf.get('borderId')=='0'
        assert not styles.findall('.//s:b',N)
        assert root.find('.//s:pane',N) is None
        assert root.find('s:cols',N) is None
        assert all('ht' not in row.attrib and 'customHeight' not in row.attrib
                   for row in root.findall('s:sheetData/s:row',N))

def test_export_filename_uses_beijing_download_time_and_safe_brand():
    from collected_workbook import export_filename
    from datetime import datetime, timezone
    now=datetime(2026,11,17,16,5,9,tzinfo=timezone.utc)
    assert export_filename('演示品牌丙',now)=='演示品牌丙-20261118-000509.xlsx'
    assert export_filename('品牌/甲:乙\r\n',now)=='品牌_甲_乙-20261118-000509.xlsx'

def test_export_source_failure_is_explicit_and_long_ids_stay_text():
    from collected_workbook import workbook
    docs=[dict(name='失败原表',status='source_failed',reason='SOURCE_QUERY_FAILED',headers=['商品ID'],rows=[]),
          dict(name='商品',status='available',headers=['商品ID'],rows=[{}, {'cells':[{'value':'123456789012345678'}]}])]
    with zipfile.ZipFile(io.BytesIO(workbook(docs))) as z:
        assert 'SOURCE_QUERY_FAILED' in z.read('xl/worksheets/sheet1.xml').decode()
        assert '123456789012345678' in z.read('xl/worksheets/sheet2.xml').decode()
        assert 'inlineStr' in z.read('xl/worksheets/sheet2.xml').decode()

def test_workbook_limit_rejects_instead_of_truncating():
    import collected_workbook as m
    with pytest.raises(ValueError,match='EXPORT_CELL_LIMIT'):
        m.workbook([dict(name='test',status='available',headers=['a','b'],rows=[{}, {'cells':[]}])],max_cells=1)

def test_pivot_duplicate_columns_match_reference_by_position_and_meaning():
    from collected_workbook import rule_for,display
    name='T1-人群价格带'
    assert display('1567',rule_for(name,'总计_近30天下单人数',2))=='1,567'
    assert display('0.2643',rule_for(name,'总计_近30天下单人数',3))=='26.43%'
    assert rule_for(name,'unrelated field',3)['display']=='text'
    assert rule_for('T2-经营概览-品牌汇总','全量_净G(月环比)')['display']=='percent2'
