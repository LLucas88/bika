"""Display-only contract and bounded OOXML writer; never evaluates source formulas."""
import io, json, re, zipfile
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from datetime import datetime, timezone, timedelta
from xml.sax.saxutils import escape, quoteattr

CONTRACT=json.loads(Path(__file__).with_name('collected-display.json').read_text(encoding='utf-8'))
RULES={s['name']:{f['label']:f for f in s['fields']} for s in CONTRACT['sheets']}
NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
FORMATS=['@','#,##0','#,##0.00','0.00%']

def export_filename(brand, now=None):
    now = now or datetime.now(timezone.utc)
    safe = re.sub(r'[\x00-\x1f\x7f]', '', str(brand))
    safe = re.sub(r'[\\/:*?"<>|]', '_', safe).strip(' .')[:100] or '品牌'
    stamp = now.astimezone(timezone(timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
    return f'{safe}-{stamp}.xlsx'

def rule_for(sheet,label,index=None):
    fields=next((s['fields'] for s in CONTRACT['sheets'] if s['name']==sheet),[])
    alias=label
    # Source API includes the metric in comparison headers; the supplied workbook
    # uses repeated comparison headings. This changes labels only, never ratios.
    match=re.fullmatch(r'(.+?)_(.+)\((月环比|月同比)\)',label)
    if match:alias=match[1]+'_'+match[3]
    if sheet=='T1-人群资产占比' and label=='MTD用户规模(月同比)':alias='月同比'
    if index is not None and 0<=index<len(fields):
        candidate=fields[index]
        if alias==candidate['label'] or (sheet=='T1-人群价格带' and label.endswith('_'+candidate['label'])):return candidate
    return RULES.get(sheet,{}).get(alias,{'label':label,'display':'text','excel_format':'@'})

def number(value):
    if value is None or not re.fullmatch(r'[-+]?\d+(\.\d+)?([eE][-+]?\d+)?%?',str(value)):return None
    try:
        s=str(value);n=Decimal(s.rstrip('%'))
        if not n.is_finite() or abs(n.adjusted())>30:return None
        return n/100 if s.endswith('%') else n
    except InvalidOperation:return None

def display(value,rule):
    if value is None or value=='':return '—'
    kind=rule['display'];s=str(value)
    if kind in ('month','day'):
        raw=s.split(' ')[0].split('T')[0].replace('-','').replace('/','')
        try:
            date=datetime.strptime(raw,'%Y%m' if len(raw)==6 else '%Y%m%d')
            return date.strftime('%Y%m' if kind=='month' else '%Y%m%d')
        except ValueError:return s
    n=number(s)
    if n is None or kind=='text':return s
    with localcontext() as ctx:
        ctx.prec=50
        digits=0 if kind in ('integer','text_integer') else 2
        n=(n*100 if kind=='percent2' else n).quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
        return format(n,('' if kind.startswith('text_') or kind=='percent2' else ',')+f'.{digits}f')+('%' if kind=='percent2' else '')

def col(i):
    s=''
    while i:i,r=divmod(i-1,26);s=chr(65+r)+s
    return s

def clean(s):
    return re.sub('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]','',str(s))

def cell(ref,value,style,numeric=False):
    if value is None:return f'<c r="{ref}" s="{style}"/>'
    if numeric:return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(clean(value))}</t></is></c>'

def workbook(documents,max_cells=1000000):
    """All approved documents, source order; unavailable sources explicitly labelled."""
    if sum(max(1,len(d['rows']))*len(d['headers']) for d in documents)>max_cells:raise ValueError('EXPORT_CELL_LIMIT')
    buf=io.BytesIO();names=set();sheets=[];types=[];rels=[];raw_bytes=0
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for i,d in enumerate(documents,1):
            export_name=next((s['export_name'] for s in CONTRACT['sheets'] if s['name']==d['name']),d['name'])
            name=re.sub(r'[\\/*?:\[\]]','_',export_name)[:31].strip("'") or '原表'
            if name in names:name=name[:26]+f'_{i}'
            names.add(name)
            sheets.append(f'<sheet name={quoteattr(clean(name))} sheetId="{i}" r:id="rId{i}"/>')
            rels.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>')
            types.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            labels=d['headers'];shown=[rule_for(d['name'],v,j).get('label',v) for j,v in enumerate(labels)]
            rows=['<row r="1">'+''.join(cell(f'{col(j+1)}1',v,1) for j,v in enumerate(shown))+'</row>']
            if d['status']=='source_failed':
                rows.append('<row r="2">'+cell('A2','源表不可用：'+(d.get('reason') or 'NOT_COLLECTED'),2)+'</row>')
            else:
                for rn,row in enumerate(d['rows'][1:],2):
                    if len(row['cells'])!=len(labels):raise ValueError('INVALID_EXPORT_ROW')
                    cells=[]
                    for j,c in enumerate(row['cells']):
                        rule=rule_for(d['name'],labels[j],j);v=c['value'];n=number(v);fmt=rule['excel_format']
                        numeric=fmt!='@' and n is not None
                        # Excel only stores 15 significant digits. Round excessive fractional
                        # precision to the approved display scale; never round long identifiers.
                        if numeric and len(n.as_tuple().digits)>15:
                            digits=4 if fmt=='0.00%' else 2 if fmt=='#,##0.00' else 0
                            with localcontext() as ctx:
                                ctx.prec=50;n=n.quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
                            numeric=len(n.as_tuple().digits)<=15
                        if not numeric and v is not None and rule['display'] in ('month','day','text_integer','text_decimal2'):v=display(v,rule)
                        cells.append(cell(f'{col(j+1)}{rn}',str(n) if numeric else v,2+FORMATS.index(fmt),numeric))
                    rows.append(f'<row r="{rn}">'+''.join(cells)+'</row>')
            xml=f'<worksheet xmlns="{NS}"><sheetData>'+''.join(rows)+'</sheetData></worksheet>'
            raw_bytes+=len(xml.encode())
            if raw_bytes>64*1024*1024:raise ValueError('EXPORT_BYTE_LIMIT')
            z.writestr(f'xl/worksheets/sheet{i}.xml',xml)
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{NS}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'+''.join(sheets)+'</sheets></workbook>')
        rels.append('<Relationship Id="styles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(rels)+'</Relationships>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'+''.join(types)+'</Types>')
        xfs=['<xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>']*2
        for fmtid in (49,3,4,10):
            xfs.append(f'<xf numFmtId="{fmtid}" fontId="0" fillId="0" borderId="0" applyNumberFormat="1"/>')
        z.writestr('xl/styles.xml',f'<styleSheet xmlns="{NS}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="6">'+''.join(xfs)+'</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    if buf.tell()>20*1024*1024:raise ValueError('EXPORT_FILE_LIMIT')
    return buf.getvalue()
