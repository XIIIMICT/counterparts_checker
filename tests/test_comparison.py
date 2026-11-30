"""Tests for stage 4: comparison sheet (raw_* -> service -> DaData fields)."""

import pandas as pd

from comparison import Context, build_comparison, found_by_kind
from queries import build_queries
from settings import RAW_PREFIX, SERVICE_COLUMNS, Settings

FIELDS = {
    "data.name.short_with_opf": "shortname",
    "data.inn": "inn",
    "data.ogrn": "ogrn",
    "data.kpp": "kpp",
    "data.branch_type": "is_main",
    "data.type": "is_legal",
    "data.opf.code": "opf_code",
    "data.hid": "dadata_id",
    "data.address.value": "address",
}

RAW_KEYS = ("inn", "ogrn", "kpp")


def make_settings(fields: dict[str, str] | None = None) -> Settings:
    return Settings(
        accounts=[],
        sheets={"raw": "raw", "queries": "queries", "dadata": "dadata", "comparison": "comparison"},
        fields=fields or FIELDS,
    )


def make_raw(data: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(data)


def make_dadata(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def make_ctx(counts, found_values, dadata):
    return Context(counts=counts, found_values=found_values, by_rn={}, data_columns=[], dadata=dadata)


def build(raw, queries, dadata, settings=None):
    return build_comparison(raw, queries, dadata, settings or make_settings())


def raw_cols(raw) -> list[str]:
    return [RAW_PREFIX + str(c) for c in raw.columns]


# --- column order / composition -------------------------------------------


def test_columns_order_raw_then_service_then_fields():
    raw = make_raw([{"id": "1", "inn": "111", "ogrn": "222", "kpp": "770301001", "shortname": "Alfa"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert comparison.columns.tolist() == [
        *raw_cols(raw),
        *SERVICE_COLUMNS,
        *FIELDS.values(),
    ]


def test_raw_columns_are_prefixed():
    raw = make_raw([{"inn": "111", "ogrn": "222", "kpp": "770301001"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert list(comparison.columns[: len(raw.columns)]) == ["raw_inn", "raw_ogrn", "raw_kpp"]


def test_raw_values_copied_and_keys_renamed():
    raw = make_raw([{"id": "X", "inn": "077012345678", "ogrn": "222", "kpp": "770301001", "name": "Ромашка"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    row = comparison.iloc[0]
    assert row["raw_id"] == "X"
    assert row["raw_inn"] == "077012345678"
    assert row["raw_ogrn"] == "222"
    assert row["raw_kpp"] == "770301001"
    assert row["raw_name"] == "Ромашка"
    assert "inn" in comparison.columns  # DaData field (empty here)
    assert row["inn"] is None


def test_all_raw_columns_including_validity_flags():
    raw = pd.DataFrame(
        [{"id": "1", "inn": "111", "is_inn_valid": True, "kpp": "770301001", "is_kpp_valid": True, "ogrn": "222"}]
    )
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert comparison.columns[: len(raw.columns)].tolist() == [
        "raw_id",
        "raw_inn",
        "raw_is_inn_valid",
        "raw_kpp",
        "raw_is_kpp_valid",
        "raw_ogrn",
    ]
    assert comparison.iloc[0]["raw_is_inn_valid"] is True or comparison.iloc[0]["raw_is_inn_valid"] == True  # noqa: E712


def test_no_blank_id_or_timestamp_columns():
    raw = make_raw([{"inn": "111"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    for name in ("id", "sc_id", "org_status_id", "created_at", "updated_at", "deleted_at"):
        assert name not in comparison.columns


def test_no_duplicate_column_names():
    raw = make_raw([{"shortname": "Alfa", "inn": "111"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert len(set(comparison.columns)) == len(comparison.columns)


# --- ogrn-dependent service columns ---------------------------------------


def test_no_ogrn_column_omits_ogrn_service_columns():
    raw = make_raw([{"inn": "111", "kpp": "770301001"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert "found_by_ogrn" not in comparison.columns
    assert "inn_ogrn_match" not in comparison.columns
    assert "found_by_inn" in comparison.columns
    assert "raw_ogrn" not in comparison.columns


def test_ogrn_column_present_keeps_ogrn_service_columns():
    raw = make_raw([{"inn": "111", "ogrn": "222"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert "found_by_ogrn" in comparison.columns
    assert "inn_ogrn_match" in comparison.columns


def test_empty_cells_are_none_not_na_text():
    """No `<NA>` text: empty values become real empty cells."""
    raw = make_raw([{"inn": "111", "ogrn": "", "kpp": "770301001"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    row = comparison.iloc[0]
    assert row["shortname"] is None
    assert row["dadata_id"] is None
    assert str(row["shortname"]) != "<NA>"


# --- service flags ---------------------------------------------------------


def test_found_by_executed():
    ctx = make_ctx({("inn", "111"): 3, ("ogrn", "222"): 0}, set(), make_dadata([]))
    assert found_by_kind("111", "inn", ctx) == 3
    assert pd.isna(found_by_kind(None, "inn", ctx))


def test_found_by_unqueried_is_na():
    ctx = make_ctx({}, set(), make_dadata([]))
    assert pd.isna(found_by_kind("abc", "inn", ctx))


def test_found_by_trimmed_value():
    ctx = make_ctx({("inn", "111"): 3}, set(), make_dadata([]))
    assert found_by_kind(" 111 ", "inn", ctx) == 3


def test_found_by_cache_hit():
    raw = make_raw([{"inn": "111"}, {"inn": "999"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 2
    dadata = make_dadata(
        [
            {"raw_row_number": 2, "query_type": "inn", "query_value": "111", "data.inn": "111", "data.ogrn": "1"},
            {"raw_row_number": 2, "query_type": "inn", "query_value": "111", "data.inn": "999", "data.ogrn": "2"},
        ]
    )
    row_999 = build(raw, queries, dadata).iloc[1]
    assert row_999["found_by_inn"] == 2


def test_match_flags_use_kpp_match():
    raw = make_raw([{"inn": "111", "ogrn": "222", "kpp": "77"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 2
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.kpp": "77",
                "data.hid": "a",
            },
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "333",
                "data.ogrn": "444",
                "data.kpp": "55",
                "data.hid": "b",
            },
        ]
    )
    comparison = build(raw, queries, dadata)
    assert comparison["inn_ogrn_match"].tolist() == [True]
    assert comparison["kpp_match"].tolist() == [True]
    assert "kpp_matches" not in comparison.columns
    assert len(comparison) == 1
    assert comparison.iloc[0]["dadata_id"] == "a"


def test_matching_uses_normalized_values():
    raw = make_raw([{"inn": " 111 ", "ogrn": 222.0, "kpp": " 77 "}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 2
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.kpp": "77",
                "data.hid": "a",
            },
        ]
    )
    comparison = build(raw, queries, dadata)
    assert comparison["inn_ogrn_match"].tolist() == [True]
    assert comparison["kpp_match"].tolist() == [True]
    assert comparison.iloc[0]["dadata_id"] == "a"


def test_rule1_kpp_matches():
    raw = make_raw([{"inn": "111", "ogrn": "222", "kpp": "77"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 2
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.kpp": "77",
                "data.hid": "a",
            },
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.kpp": "88",
                "data.hid": "b",
            },
        ]
    )
    comparison = build(raw, queries, dadata)
    assert len(comparison) == 1
    assert comparison.iloc[0]["dadata_id"] == "a"


def test_rule2_no_kpp():
    raw = make_raw([{"inn": "111", "ogrn": "222"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 2
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.hid": "a",
            },
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "999",
                "data.hid": "b",
            },
        ]
    )
    comparison = build(raw, queries, dadata)
    assert len(comparison) == 1
    assert comparison.iloc[0]["dadata_id"] == "a"


def test_rule2_not_triggered_when_zero_found():
    raw = make_raw([{"inn": "111", "ogrn": "222"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 0
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.hid": "a",
            }
        ]
    )
    comparison = build(raw, queries, dadata)
    assert len(comparison) == 1
    assert pd.isna(comparison.iloc[0]["dadata_id"])


def test_dedup_by_hid():
    raw = make_raw([{"inn": "111", "ogrn": "222"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 1
    queries.loc[1, "found_count"] = 1
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.hid": "H1",
            },
            {
                "raw_row_number": 2,
                "query_type": "ogrn",
                "query_value": "222",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.hid": "H1",
            },
        ]
    )
    comparison = build(raw, queries, dadata)
    assert len(comparison) == 1
    assert comparison.iloc[0]["dadata_id"] == "H1"


def test_not_found_row_kept_with_empty_dadata_fields():
    raw = make_raw([{"inn": "111", "ogrn": "222"}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    assert len(comparison) == 1
    assert comparison.iloc[0]["found_by_inn"] == 0
    assert comparison.iloc[0]["found_by_ogrn"] == 0
    assert pd.isna(comparison.iloc[0]["shortname"])
    assert pd.isna(comparison.iloc[0]["dadata_id"])


def test_dadata_values_written_as_plain_text():
    """No bool conversion: MAIN/LEGAL and all other values stay as-is."""
    raw = make_raw([{"inn": "111", "ogrn": "222", "kpp": "77"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 1
    dadata = make_dadata(
        [
            {
                "raw_row_number": 2,
                "query_type": "inn",
                "query_value": "111",
                "data.inn": "111",
                "data.ogrn": "222",
                "data.kpp": "77",
                "data.hid": "H1",
                "data.name.short_with_opf": "ООО Ромашка",
                "data.branch_type": "MAIN",
                "data.type": "LEGAL",
                "data.opf.code": "12300",
                "data.address.value": "г Москва",
            },
        ]
    )
    row = build(raw, queries, dadata).iloc[0]
    assert row["shortname"] == "ООО Ромашка"
    assert row["is_main"] == "MAIN"  # plain text, not True
    assert row["is_legal"] == "LEGAL"
    assert row["opf_code"] == "12300"
    assert row["dadata_id"] == "H1"
    assert row["address"] == "г Москва"


def test_custom_fields_change_columns():
    settings = make_settings({"data.inn": "ИНН", "data.hid": "DaData_ID"})
    raw = make_raw([{"inn": "111"}])
    queries = build_queries(raw)
    queries.loc[0, "found_count"] = 1
    dadata = make_dadata(
        [{"raw_row_number": 2, "query_type": "inn", "query_value": "111", "data.inn": "111", "data.hid": "H1"}]
    )
    comparison = build(raw, queries, dadata, settings)
    assert comparison.columns.tolist() == [
        "raw_inn",
        "query_type",
        "query_value",
        "is_inn_valid",
        "is_kpp_valid",
        "found_by_inn",
        "kpp_match",
        "ИНН",
        "DaData_ID",
    ]
    assert comparison.iloc[0]["ИНН"] == "111"
    assert comparison.iloc[0]["DaData_ID"] == "H1"


def test_service_flags_projected():
    raw = make_raw([{"inn": "111", "ogrn": "222", "is_inn_valid": True, "is_kpp_valid": False}])
    comparison = build(raw, build_queries(raw), make_dadata([]))
    row = comparison.iloc[0]
    assert row["query_type"] == "inn"
    assert row["query_value"] == "111"
    assert bool(row["is_inn_valid"]) is True
    assert bool(row["is_kpp_valid"]) is False
