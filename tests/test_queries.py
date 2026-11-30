"""Tests for stage 2: building the queries sheet."""

import pandas as pd
import pytest

from queries import build_queries, raw_row_numbers


def make_raw(data: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(data)


def test_raw_row_numbers():
    raw = make_raw([{"inn": "1"}, {"inn": "2"}, {"inn": "3"}])
    assert list(raw_row_numbers(raw)) == [2, 3, 4]


def test_queries_dedup_and_order():
    raw = make_raw(
        [
            {"inn": "111", "ogrn": "77"},
            {"inn": "111", "ogrn": "88"},
            {"inn": "222", "ogrn": "77"},
        ]
    )
    queries = build_queries(raw)
    assert queries["query_value"].tolist() == ["111", "77", "88", "222"]
    assert queries["query_type"].tolist() == ["inn", "ogrn", "ogrn", "inn"]
    assert queries["raw_row_number"].tolist() == [2, 2, 3, 4]


def test_queries_first_row_number_kept():
    raw = make_raw([{"inn": "111"}, {"inn": "111"}])
    queries = build_queries(raw)
    assert len(queries) == 1
    assert queries.iloc[0]["raw_row_number"] == 2


def test_queries_skip_invalid():
    raw = make_raw([{"inn": "abc"}, {"inn": "123"}, {"inn": ""}, {"inn": None}])
    queries = build_queries(raw)
    assert queries["query_value"].tolist() == ["123"]


def test_queries_skip_invalid_ogrn_and_empty():
    raw = make_raw([{"inn": "111", "ogrn": "abc"}, {"inn": "222", "ogrn": ""}, {"inn": "333", "ogrn": "77"}])
    queries = build_queries(raw)
    assert queries["query_type"].tolist() == ["inn", "inn", "inn", "ogrn"]
    assert queries["query_value"].tolist() == ["111", "222", "333", "77"]


def test_queries_without_ogrn_column():
    raw = make_raw([{"inn": "111"}])
    queries = build_queries(raw)
    assert queries["query_type"].tolist() == ["inn"]


def test_queries_empty_raw():
    queries = build_queries(make_raw([]))
    assert queries.empty


@pytest.mark.parametrize("value", [7707083893, 7.707083893e09, " 7707083893 ", "7707083893"])
def test_queries_normalized_values(value):
    raw = make_raw([{"inn": value}])
    queries = build_queries(raw)
    assert queries.iloc[0]["query_value"] == "7707083893"
