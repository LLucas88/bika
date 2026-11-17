"""Operator-approved source identities. Browser input cannot create a route."""
import json
from pathlib import Path


def approved_scope(brand_id, brand_name):
    registry = json.loads(Path(__file__).with_name('approved-source-brands.json').read_text(encoding='utf-8'))
    if registry['version'] != 1:
        raise ValueError('invalid_brand_registry')
    rows = registry['brands']
    ids = [i for r in rows for i in r['ids']]
    if len(set(ids)) != len(ids) or len({r['name'] for r in rows}) != len(rows):
        raise ValueError('ambiguous_brand_registry')
    matches = [r for r in rows if r['source_id'] == brand_id and r['name'] == brand_name]
    if len(matches) != 1:
        raise ValueError('unapproved_brand_scope')
    return matches[0]
