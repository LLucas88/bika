MONTHLY_FEED = 'quark_monthly_v1'
import hashlib
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from receiver import store



def test_malformed_json_not_stored(tmp_path):
    blob=b'{"test_only": false}'
    with pytest.raises(HTTPException) as e:
        store(SimpleNamespace(file=BytesIO(blob)),tmp_path,hashlib.sha256(blob).hexdigest(),api_table=True)
    assert e.value.status_code==422
    assert not list(tmp_path.iterdir())


