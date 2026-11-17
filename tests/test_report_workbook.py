import io
import zipfile
import pytest


def book(value='12.340', second='Other'):
    b=io.BytesIO()
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    with zipfile.ZipFile(b,'w') as z:
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="CRM" r:id="r1"/><sheet name="{second}" r:id="r2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships><Relationship Id="r1" Target="worksheets/s1.xml"/><Relationship Id="r2" Target="worksheets/s2.xml"/></Relationships>')
        sheet=f'<worksheet xmlns="{ns}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>金额</t></is></c><c r="B1" t="inlineStr"><is><t>金额</t></is></c></row><row r="2"><c r="A2"><v>{value}</v></c><c r="C2" t="inlineStr"><is><t>&lt;script&gt;</t></is></c></row></sheetData><mergeCells><mergeCell ref="A1:B1"/></mergeCells></worksheet>'
        z.writestr('xl/worksheets/s1.xml',sheet)
        z.writestr('xl/worksheets/s2.xml',sheet)
    return b.getvalue()


def test_all_sheets_preserve_precision_positions_and_missing():
    from core.report_workbook import parse
    result=parse(book())
    assert len(result)==2
    assert result[0]['rows'][1]['cells'][0]['value']=='12.340'
    assert result[0]['rows'][1]['cells'][1]['value'] is None
    assert result[0]['rows'][1]['cells'][2]['value']=='<script>'
    assert result[0]['merges']==['A1:B1']
    assert result[0]['headers'][:2]==['金额','金额']


def test_duplicate_sheets_rejected():
    from core.report_workbook import parse
    with pytest.raises(ValueError): parse(book(second='CRM'))


def test_nonfinite_numeric_rejected():
    from core.report_workbook import parse
    with pytest.raises(ValueError): parse(book(value='NaN'))


def test_source_failure_marker_is_not_business_data():
    from core.report_workbook import source_status
    assert source_status(['导出失败，找运营伙伴'], 1) == 'source_failed'
    assert source_status(['金额'], 1) == 'empty'


def test_database_contract_uses_position_and_snapshot_not_order_grain():
    from core.report_workbook import parse, contract
    c=contract(parse(book())[0],1)
    assert c['relation']=='report_source.sheet_001'
    assert c['grain']=='source_snapshot_row'
    assert c['columns'][0]['name']=='c001'
    assert c['columns'][1]['name']=='c002'
    assert c['automatic_aggregation'] is False
