"""Tests for config.yaml: accounts, sheet names, field mapping."""

import pytest

from settings import RAW_PREFIX, SERVICE_COLUMNS, load_settings, parse_settings

MINIMAL = {
    "accounts": [{"name": "main", "token": "t1", "secret": "s1"}],
    "sheets": {"raw": "raw", "queries": "q", "dadata": "", "comparison": "result"},
    "fields": {"data.inn": "inn", "data.hid": "dadata_id"},
}


def write_config(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_settings_full():
    settings = parse_settings(MINIMAL)
    assert settings.accounts == [{"name": "main", "token": "t1", "secret": "s1"}]
    assert settings.sheets == {"raw": "raw", "queries": "q", "dadata": "", "comparison": "result"}
    assert settings.fields == {"data.inn": "inn", "data.hid": "dadata_id"}
    assert settings.comparison_sheet == "result"
    assert settings.columns(["inn", "ogrn"]) == (
        "raw_inn",
        "raw_ogrn",
        *SERVICE_COLUMNS,
        "inn",
        "dadata_id",
    )
    assert settings.columns(["inn"]) == (
        "raw_inn",
        "query_type",
        "query_value",
        "is_inn_valid",
        "is_kpp_valid",
        "found_by_inn",
        "kpp_match",
        "inn",
        "dadata_id",
    )


def test_load_settings_from_file(tmp_path):
    path = write_config(
        tmp_path,
        "accounts:\n  - name: main\n    token: t\n    secret: s\n"
        "sheets:\n  raw: raw\n  queries:\n  dadata: ''\n  comparison: cmp\n"
        "fields:\n  data.inn: inn\n",
    )
    settings = load_settings(path)
    assert settings.sheets["queries"] == ""
    assert settings.columns(["inn"]) == (
        "raw_inn",
        "query_type",
        "query_value",
        "is_inn_valid",
        "is_kpp_valid",
        "found_by_inn",
        "kpp_match",
        "inn",
    )


def test_load_settings_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="Config file not found"):
        load_settings(tmp_path / "nope.yaml")


# --- accounts --------------------------------------------------------------


def test_accounts_default_name_and_optional_secret():
    data = {**MINIMAL, "accounts": [{"token": "  t1  "}, {"name": "b", "token": "t2", "secret": "  "}]}
    settings = parse_settings(data)
    assert settings.accounts == [
        {"name": "account-1", "token": "t1", "secret": None},
        {"name": "b", "token": "t2", "secret": None},
    ]


@pytest.mark.parametrize(
    "accounts",
    [
        [],
        {"token": "t"},
        [{"name": "x"}],
        [{"token": ""}],
        ["t1 s1"],
    ],
)
def test_rejects_bad_accounts(accounts):
    with pytest.raises((TypeError, ValueError), match=r"(?i)account|token"):
        parse_settings({**MINIMAL, "accounts": accounts})


# --- sheets ----------------------------------------------------------------


def test_sheets_empty_means_skip():
    data = {**MINIMAL, "sheets": {"raw": None, "queries": "", "dadata": "", "comparison": "cmp"}}
    settings = parse_settings(data)
    assert settings.sheets == {"raw": "", "queries": "", "dadata": "", "comparison": "cmp"}


def test_sheets_renamed():
    data = {**MINIMAL, "sheets": {"raw": "Исходные", "queries": "Запросы", "dadata": "Ответы", "comparison": "Итог"}}
    settings = parse_settings(data)
    assert settings.comparison_sheet == "Итог"
    assert settings.sheets["raw"] == "Исходные"


@pytest.mark.parametrize("value", ["", None])
def test_comparison_cannot_be_empty(value):
    data = {**MINIMAL, "sheets": {"raw": "raw", "queries": "q", "dadata": "d", "comparison": value}}
    with pytest.raises(ValueError, match="comparison"):
        parse_settings(data)


def test_sheets_must_be_mapping():
    with pytest.raises(TypeError, match="sheets"):
        parse_settings({**MINIMAL, "sheets": ["raw", "comparison"]})


def test_sheet_names_must_be_unique():
    data = {**MINIMAL, "sheets": {"raw": "x", "queries": "x", "dadata": "", "comparison": "cmp"}}
    with pytest.raises(ValueError, match="unique"):
        parse_settings(data)


# --- fields ----------------------------------------------------------------


def test_fields_must_be_mapping():
    with pytest.raises(ValueError, match="fields"):
        parse_settings({**MINIMAL, "fields": []})


def test_fields_reserve_service_columns():
    data = {**MINIMAL, "fields": {"data.inn": "kpp_match"}}
    with pytest.raises(ValueError, match="reserved"):
        parse_settings(data)


def test_fields_unique_column_names():
    data = {**MINIMAL, "fields": {"data.inn": "inn", "data.ogrn": "inn"}}
    with pytest.raises(ValueError, match="unique"):
        parse_settings(data)


def test_fields_reject_empty_selector_or_column():
    with pytest.raises(ValueError, match=r"(?i)selector|column"):
        parse_settings({**MINIMAL, "fields": {"": "inn"}})
    with pytest.raises(ValueError, match=r"(?i)selector|column"):
        parse_settings({**MINIMAL, "fields": {"data.inn": ""}})


def test_fields_reserve_raw_prefix():
    data = {**MINIMAL, "fields": {"data.inn": "raw_inn"}}
    with pytest.raises(ValueError, match="reserved"):
        parse_settings(data)


def test_fields_order_is_preserved():
    data = {**MINIMAL, "fields": {"data.name.full": "fullname", "data.inn": "inn", "data.hid": "dadata_id"}}
    settings = parse_settings(data)
    assert settings.fields
    assert list(settings.fields.values()) == ["fullname", "inn", "dadata_id"]
    assert settings.columns(["id"])[0] == RAW_PREFIX + "id"


def test_raw_columns_prefixes_every_source_column():
    settings = parse_settings(MINIMAL)
    assert settings.raw_columns(["id", "inn", "shortname"]) == ("raw_id", "raw_inn", "raw_shortname")


def test_service_columns_skip_ogrn_when_absent():
    settings = parse_settings(MINIMAL)
    assert "found_by_ogrn" in settings.service_columns(has_ogrn=True)
    assert "inn_ogrn_match" in settings.service_columns(has_ogrn=True)
    assert "found_by_ogrn" not in settings.service_columns(has_ogrn=False)
    assert "inn_ogrn_match" not in settings.service_columns(has_ogrn=False)
    assert "found_by_inn" in settings.service_columns(has_ogrn=False)
