"""Finite daytime catch-up; never recollect an already complete Beijing-day snapshot."""
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
ROOT = Path('/opt/bi-collector-isolated')


def complete_today(status, now, brand='演示品牌丙'):
    if status.get('collection_status') == 'partial' or status.get('unavailable_table_count', 0):
        return False
    version = status.get('plan_version', 1)
    expected = (8 if version == 1 else 17 if version == 2 else 32 if version == 3 and brand=='演示品牌乙' else None) if type(version) is int else None
    if not (status.get('status') == 'exported' and status.get('test_only') is True
            and status.get('brand') == brand
            and expected is not None
            and status.get('completed_chunks') == status.get('total_chunks') == expected
            and (version == 1 or status.get('table_count') == 36)):
        return False
    try:
        # Python 3.6 on the ECS host; parse the collector's UTC ISO timestamp.
        started = datetime.strptime(status['started_at'], '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=timezone.utc)
        completed = datetime.strptime(status['completed_at'], '%Y-%m-%dT%H:%M:%S.%fZ').replace(tzinfo=timezone.utc)
        return started <= completed <= now and started.astimezone(BEIJING).date() == now.astimezone(BEIJING).date()
    except (KeyError, ValueError, TypeError):
        return False


def exported_today(status, now, brand='演示品牌丙'):
    if complete_today(status, now, brand):return True
    available=status.get('available_table_count');missing=status.get('unavailable_table_count')
    reasons=status.get('unavailable_reasons',['SOURCE_CATEGORY_MISSING'])
    if (brand not in {'演示品牌甲','演示品牌乙','演示品牌丙','演示品牌丁'} or status.get('collection_status')!='partial'
        or type(available) is not int or type(missing) is not int
        or not 0<available<36 or available+missing!=36
        or not reasons or not set(reasons)<= {'SOURCE_CATEGORY_MISSING','SOURCE_DEPENDENCY_UNAVAILABLE','SOURCE_QUERY_FAILED','SOURCE_DATE_UNCONFIRMED'}):
        return False
    return complete_today(dict(status,collection_status='complete',unavailable_table_count=0),now,brand)


def accepted_today(status, now, brand='演示品牌丙'):
    # Query failures must retry at the next scheduled catch-up, even after partial ingestion.
    return exported_today(status,now,brand) and (
        status.get('collection_status')!='partial' or
        (brand=='演示品牌乙' and status.get('unavailable_table_count')==5 and status.get('available_table_count')==31
         and status.get('unavailable_reasons',['SOURCE_CATEGORY_MISSING'])==['SOURCE_CATEGORY_MISSING']))


def main():
    try:
        status = json.loads((ROOT / 'state/collector/collection-status.json').read_text())
    except (OSError, ValueError):
        status = {}
    if complete_today(status, datetime.now(timezone.utc)):
        print('TODAY_COMPLETE_SKIP_COLLECTION')
        return 0
    return subprocess.call(['/usr/bin/docker', 'compose', 'run', '--rm', '--name',
                            'bi-source-daily', 'collector'], cwd=str(ROOT))


if __name__ == '__main__':
    raise SystemExit(main())
