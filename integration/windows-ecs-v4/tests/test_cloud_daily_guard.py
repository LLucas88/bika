from datetime import datetime, timezone
import pytest
from cloud_daily_guard import complete_today


@pytest.mark.parametrize('change,expected', [
    ({}, True), ({'status': 'blocked'}, False), ({'test_only': False}, False),
    ({'completed_chunks': 7}, False), ({'brand': 'other'}, False),
    ({'started_at': '2026-10-29T04:00:00.000Z'}, False),
    ({'completed_at': '2026-10-31T00:00:00.000Z'}, False),
    ({'started_at': 'invalid'}, False),
])
def test_daily_skip_only_valid_completed_beijing_day(change, expected):
    status = dict(status='exported', test_only=True, brand='演示品牌丙',
                  completed_chunks=8, total_chunks=8,
                  started_at='2026-10-29T17:00:00.000Z', completed_at='2026-10-29T17:10:00.000Z')
    assert complete_today(dict(status, **change), datetime(2026, 10, 30, 2, tzinfo=timezone.utc)) is expected


def test_empty_status_cannot_skip():
    assert not complete_today({}, datetime.now(timezone.utc))

@pytest.mark.parametrize('change,expected', [({},True),({'completed_chunks':16},False),({'table_count':35},False),({'plan_version':1},False),({'plan_version':True},False)])
def test_plan_v2_requires_all_17_groups_and_36_tables(change,expected):
    status=dict(status='exported',test_only=True,brand='演示品牌丙',plan_version=2,
                completed_chunks=17,total_chunks=17,table_count=36,
                started_at='2026-10-29T17:00:00.000Z',completed_at='2026-10-29T17:10:00.000Z')
    assert complete_today(dict(status,**change),datetime(2026,10,30,2,tzinfo=timezone.utc)) is expected


@pytest.mark.parametrize('done', [True, False])
def test_guard_skips_or_propagates_collection_failure(tmp_path, monkeypatch, done):
    import cloud_daily_guard as guard
    monkeypatch.setattr(guard, 'ROOT', tmp_path)
    monkeypatch.setattr(guard, 'complete_today', lambda status, now: done)
    calls = []
    def run(args, cwd):
        calls.append(args)
        return 2
    monkeypatch.setattr(guard.subprocess, 'call', run)
    assert guard.main() == (0 if done else 2)
    assert len(calls) == (0 if done else 1)

def test_partial_day_is_accepted_but_not_complete():
    from cloud_daily_guard import accepted_today
    now=datetime(2026,11,10,3,tzinfo=timezone.utc)
    s=dict(status='exported',test_only=True,brand='演示品牌乙',plan_version=2,
           completed_chunks=17,total_chunks=17,table_count=36,collection_status='partial',
           available_table_count=31,unavailable_table_count=5,
           started_at='2026-11-10T01:00:00.000Z',completed_at='2026-11-10T02:00:00.000Z')
    assert not complete_today(s,now,'演示品牌乙')
    assert accepted_today(s,now,'演示品牌乙')
    assert not accepted_today(s,now,'演示品牌丙')
    assert not accepted_today(dict(s,unavailable_table_count=6),now,'演示品牌乙')
