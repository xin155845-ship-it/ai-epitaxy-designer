import pytest
import os
from uuid import uuid4
from backend.app.storage import store

@pytest.fixture(scope='session',autouse=True)
def isolate_test_projects():
    # Keep test writes in the authorized workspace and separate from user data.
    store.DB=store.ROOT/'work'/'test-runs'/str(uuid4())/'projects.sqlite3'

    os.environ['EPITAXY_DATA_DIR']=str(store.DB.parent/'user-data')
