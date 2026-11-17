"""Real approved reader boundary; both engines, no mocked DB protocol."""
import os

import pytest

from core.sources.reader import SourceReader, SourceError


@pytest.mark.parametrize('engine', ['pg', 'mysql'])
def test_consistent_snapshot_pages_are_bounded_and_organization_scoped(engine):
    reader = SourceReader(os.environ['SOURCE_REGISTRY_PATH'], engine, 'reader-'+engine)
    reader.approved_schema = reader.schema_fingerprint()
    with reader.scan('synthetic.orders', ('id','org_key','store_key','updated_at','amount'),
                     'org_key', ('A',), 'id', 'updated_at', batch_size=1) as scan:
        pages = list(scan.pages())
        assert [row['id'] for page in pages for row in page] == [1, 3]
        assert all(len(page) == 1 for page in pages)
        assert scan.upper.tzinfo is not None
    with pytest.raises(SourceError, match='READ_BOUND_REQUIRED'):
        with reader.scan('synthetic.orders', ('id',), 'org_key', (), 'id', 'updated_at'):
            pass
