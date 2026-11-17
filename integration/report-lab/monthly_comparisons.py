"""Approved source-monthly-change-v1 (2026-11-16).

Compare single same-brand observations from one immutable monthly snapshot.
Closed source months only; never aggregate ratios, fill missing periods or
compare a partial month with a complete month. Currency/metric definitions
remain those of the source sheet, with provenance in each response.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

VERSION = 'source-monthly-change-v1'
PERCENT_FIELDS = frozenset({'p1', 'p2', '进店下单转化率', '商补强度'})


def previous(period, months):
    ordinal = int(period[:4]) * 12 + int(period[4:]) - 1 - months
    y, m = divmod(ordinal, 12)
    return f'{y:04d}{m+1:02d}'


def cutoff(stamp):
    try:
        instant = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if instant.tzinfo is None:
            return None
        return instant.astimezone(timezone(timedelta(hours=8))).strftime('%Y%m')
    except (ValueError, TypeError, AttributeError):
        return None


def compute(current, baseline, period, target, metric, capture_month):
    unit = 'percentage_point' if metric in PERCENT_FIELDS else 'relative_change'
    result = dict(status='unavailable', value=None, display='—', reason=None,
                  baseline_period=target, unit=unit, version=VERSION)
    def unavailable(reason):
        return {**result, 'reason': reason}
    if not capture_month:
        return unavailable('未知采集时间')
    if period >= capture_month:
        return unavailable('未完整月，缺少同进度基期')
    if len(current) != 1:
        return unavailable('本期月份存在重复记录' if current else '缺少本期月份')
    if len(baseline) != 1:
        return unavailable('基期月份存在重复记录' if baseline else '缺少基期月份')
    values=[]
    for rows,label in [(current,'本期'),(baseline,'基期')]:
        raw=rows[0].get(metric)
        if raw is None or raw == '':
            return unavailable(label+'缺失')
        try:
            v=Decimal(raw)
            if not v.is_finite(): raise InvalidOperation
        except (InvalidOperation, ValueError, TypeError):
            return unavailable(label+'非数值')
        values.append(v)
    a,b=values
    if not b:
        return unavailable('基期为零')
    with localcontext() as ctx:
        ctx.prec=40
        delta=(a-b)*100 if unit=='percentage_point' else (a-b)/b
        shown=delta if unit=='percentage_point' else delta*100
        shown=shown.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        if shown == 0: shown=abs(shown)
        text=f'{shown:+,.2f}' if shown else '0.00'
        text += ' 个百分点' if unit=='percentage_point' else '%'
    return {**result,'status':'available','value':str(delta),'display':text}


def attach_comparisons(result, documents):
    from presentation import MONTHLY, records, brand_of, period_of
    sheet=next((d for d in documents if d['name']==MONTHLY),None)
    indexed={}
    for row in records(sheet):
        if brand_of(row)==result['brand'] and period_of(row):
            indexed.setdefault(period_of(row),[]).append(row)
    capture_month=cutoff(sheet.get('imported_at') if sheet else None)
    def comparisons(period, metric):
        return {kind:compute(indexed.get(period,[]),indexed.get(previous(period,offset),[]),
                             period,previous(period,offset),metric,capture_month)
                for kind,offset in [('mom',1),('yoy',12)]}
    for metric,observation in result['overview'].items():
        observation['comparisons']=comparisons(result['period'],metric)
    for point in result['trends']:
        point['comparisons']={metric:comparisons(point['period'],metric) for metric in point['values']}
    result['comparison_version']=VERSION
    any_available=any(c['status']=='available' for o in result['overview'].values() for c in o['comparisons'].values())
    result['comparison']={'status':'available' if any_available else 'unavailable','reason':'同批次、同品牌已闭月比较；百分比指标使用百分点，未完整月不与完整月混比'}
    return result
