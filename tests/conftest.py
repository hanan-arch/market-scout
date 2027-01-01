import pytest


@pytest.fixture(autouse=True)
def fresh_database(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DB", str(tmp_path / "test.duckdb"))
    monkeypatch.setenv("SCOUT_CARS_FACTS", "off")        # tests never call the public car services
    monkeypatch.setenv("SCOUT_LOAN_DATE", "")            # a real date in .env must not reach a test
