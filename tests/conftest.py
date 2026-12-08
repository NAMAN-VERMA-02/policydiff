import pytest


@pytest.fixture(autouse=True)
def database(monkeypatch, tmp_path):
    monkeypatch.setenv("POLICYDIFF_DB", str(tmp_path / "test.sqlite3"))
