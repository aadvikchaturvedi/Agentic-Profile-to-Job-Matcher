import os
import tempfile
import uuid

# Set before anything imports settings, so tests never touch a real database,
# LLM or model download.
_db = os.path.join(tempfile.mkdtemp(prefix="jobextract-test-"), "test.db")
os.environ["JOBEXTRACT_DATABASE_URL"] = f"sqlite:///{_db}"
os.environ["JOBEXTRACT_LLM_BASE_URL"] = "http://127.0.0.1:9"
os.environ["JOBEXTRACT_RETRY_BASE_DELAY"] = "0"
os.environ["GROQ_API_KEY"] = ""
os.environ["FRONTEND_URL"] = "http://localhost:3000"
os.environ["EXTENSION_ORIGIN"] = ""
os.environ["JOBEXTRACT_LLM_RATE_PER_MINUTE"] = "600000"
os.environ["HF_HUB_OFFLINE"] = "1"

import pytest
from fastapi.testclient import TestClient

from app.main import app
from new import limits
from new.db import init_db


@pytest.fixture(autouse=True)
def _db_ready():
    init_db()
    limits.reset()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def alice():
    return {"X-Client-Id": str(uuid.uuid4())}


@pytest.fixture
def bob():
    return {"X-Client-Id": str(uuid.uuid4())}
