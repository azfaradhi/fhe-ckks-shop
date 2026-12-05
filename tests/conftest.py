import json
import platform
from pathlib import Path

import pytest
import tenseal
from fastapi.testclient import TestClient

from common import ckks
from server.app import create_app

TOLERANCE = 0.05
RESULTS = ckks.ROOT / "testcases" / "results"
CATALOG = json.loads((ckks.ROOT / "config" / "catalog.json").read_text(encoding="utf-8"))
PRODUCTS = {p["product_id"]: p for p in CATALOG["products"]}
DISCOUNTS = {d["code"]: d for d in CATALOG["discounts"]}


@pytest.fixture(params=sorted(ckks.load_profiles()))
def profile(request):
    return request.param


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "shop.db"


@pytest.fixture
def http(db_path):
    with TestClient(create_app(db_path=db_path), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def record():
    def write(scenario, profile_name, inputs, steps, expected, actual, examples=None):
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = Path(RESULTS) / f"{scenario}_profil_{profile_name}.json"
        payload = {
            "skenario": scenario,
            "profil": profile_name,
            "lingkungan": {"python": platform.python_version(), "tenseal": tenseal.__version__,
                           "os": platform.platform()},
            "masukan": inputs,
            "langkah": steps,
            "diharapkan": expected,
            "aktual": actual,
        }
        if examples is not None:
            payload["contoh_json"] = examples
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return write
