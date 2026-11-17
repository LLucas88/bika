"""Generated contract fixture; contains no business sample bytes or values."""
from datetime import date, timedelta
import io
import zipfile
from xml.sax.saxutils import escape

import crm_parser as p


def workbook():
    rows = [p.HEADERS] + [[(date(2026, 7, 15) + timedelta(days=i)).strftime('%Y%m%d'),
                          '999991', 'Synthetic CI', '12.34'] + ['1'] * 21 for i in range(90)]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('xl/workbook.xml', f'<workbook xmlns="{p.NS}" xmlns:r="{p.REL}"><sheets><sheet name="{p.SHEET}" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        data = []
        for rn, row in enumerate(rows, 1):
            cells = []
            for col, value in enumerate(row):
                ref = f'{chr(65 + col)}{rn}'
                if rn == 1 or col < 3:
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
                else:
                    cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            data.append(f'<row r="{rn}">' + ''.join(cells) + '</row>')
        z.writestr('xl/worksheets/sheet1.xml', f'<worksheet xmlns="{p.NS}"><sheetData>' + ''.join(data) + '</sheetData></worksheet>')
    return stream.getvalue()
