"""Tests for the persistent SQLite QueryCache."""

import os
import sqlite3
import stat

import pytest

from cache import EXPECTED_COLUMNS, QueryCache, QueryType


def test_enum_values():
    assert QueryType.INN.value == "inn"
    assert QueryType.OGRN.value == "ogrn"
    assert set(QueryType) == {QueryType.INN, QueryType.OGRN}


def test_set_get_roundtrip(tmp_path):
    path = tmp_path / "cache.sqlite"
    cache = QueryCache(path)
    assert cache.path == path
    cache.set(QueryType.INN, "7707083893", [{"data": {"inn": "7707083893"}, "value": "SBERBANK"}])
    assert cache.get(QueryType.INN, "7707083893") == [{"data": {"inn": "7707083893"}, "value": "SBERBANK"}]
    cache.close()


def test_get_missing_returns_none(tmp_path):
    cache = QueryCache(tmp_path / "cache.sqlite")
    assert cache.get(QueryType.INN, "missing") is None
    assert cache.get(QueryType.OGRN, "missing") is None
    cache.close()


def test_set_overwrites_value(tmp_path):
    path = tmp_path / "cache.sqlite"
    cache = QueryCache(path)
    cache.set(QueryType.INN, "111", [{"value": "old"}])
    cache.set(QueryType.INN, "111", [{"value": "new"}])
    assert cache.get(QueryType.INN, "111") == [{"value": "new"}]
    cache.close()


def test_types_are_separate(tmp_path):
    cache = QueryCache(tmp_path / "cache.sqlite")
    cache.set(QueryType.INN, "111", [{"value": "inn"}])
    cache.set(QueryType.OGRN, "111", [{"value": "ogrn"}])
    assert cache.get(QueryType.INN, "111") == [{"value": "inn"}]
    assert cache.get(QueryType.OGRN, "111") == [{"value": "ogrn"}]
    cache.close()


def test_existing_valid_cache_is_reused(tmp_path):
    path = tmp_path / "cache.sqlite"
    cache = QueryCache(path)
    cache.set(QueryType.INN, "111", [{"value": "x"}])
    cache.close()
    reopened = QueryCache(path)
    assert reopened.path == path
    assert reopened.get(QueryType.INN, "111") == [{"value": "x"}]
    reopened.close()


def test_existing_cache_with_wrong_schema_falls_back(tmp_path):
    path = tmp_path / "cache.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.commit()
    conn.close()
    cache = QueryCache(path)
    assert cache.path == tmp_path / "cache_.sqlite"
    cache.set(QueryType.INN, "111", [{"value": "x"}])
    assert cache.get(QueryType.INN, "111") == [{"value": "x"}]
    cache.close()


def test_existing_cache_with_wrong_columns_falls_back(tmp_path):
    path = tmp_path / "cache.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE query_cache (type_id TEXT, value TEXT)")
    conn.commit()
    conn.close()
    cache = QueryCache(path)
    assert cache.path == tmp_path / "cache_.sqlite"
    cache.close()


def test_non_sqlite_file_falls_back(tmp_path):
    path = tmp_path / "cache.sqlite"
    path.write_text("not a database", encoding="utf-8")
    cache = QueryCache(path)
    assert cache.path == tmp_path / "cache_.sqlite"
    cache.close()


def test_multiple_bad_fallbacks(tmp_path):
    for name in ("cache.sqlite", "cache_.sqlite"):
        conn = sqlite3.connect(tmp_path / name)
        conn.execute("CREATE TABLE query_cache (type_id TEXT, value TEXT)")
        conn.commit()
        conn.close()
    cache = QueryCache(tmp_path / "cache.sqlite")
    assert cache.path == tmp_path / "cache__.sqlite"
    cache.close()


@pytest.mark.skipif(os.name == "nt" and bool(os.environ.get("CI")), reason="read-only attribute flaky on CI")
def test_readonly_cache_falls_back(tmp_path):
    path = tmp_path / "cache.sqlite"
    cache = QueryCache(path)
    cache.set(QueryType.INN, "111", [{"value": "x"}])
    cache.close()
    path.chmod(stat.S_IREAD)
    try:
        fallback = QueryCache(path)
        assert fallback.path == tmp_path / "cache_.sqlite"
        fallback.close()
    finally:
        path.chmod(stat.S_IWRITE)


def test_expected_columns_constant():
    assert EXPECTED_COLUMNS == ("type_id", "value", "found_json")
