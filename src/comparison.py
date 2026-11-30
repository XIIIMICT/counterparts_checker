"""
Stage 4: building the comparison sheet.

Specification: docs/ALGORITHM.md, section 4.

Workflow:
1. Base table: all raw columns + found_by_inn/found_by_ogrn (accounting for
   caching) + inn_ogrn_match/kpp_matches.
2. Selecting dadata rows by rules (the first matching rule wins) and expanding
   (duplicating) rows.
3. Deduplication by (raw_row_number, data.hid); rows without data.hid are kept.
4. Projection onto the `dict.counterparts_` column set (src/schema.sql): every
   column is present and named exactly as in the new SQL; ID columns stay blank.
"""

from dataclasses import dataclass, field
from typing import Any, cast

import pandas as pd

from excel import normalize_key, validate_key
from queries import raw_row_numbers
from settings import RAW_PREFIX, Settings

DADATA_KEY_COLUMNS = ("data.inn", "data.ogrn", "data.kpp")


@dataclass
class Context:
    """Auxiliary data for building the comparison sheet."""

    counts: dict[tuple[str, str], int]
    found_values: set[tuple[str, str]]
    by_rn: dict[int, pd.DataFrame]
    data_columns: list[str]
    dadata: pd.DataFrame = field(default_factory=pd.DataFrame)


def _queries_counts(queries: pd.DataFrame) -> dict[tuple[str, str], int]:
    """Return found_count by (query_type, query_value)."""
    return {(row["query_type"], str(row["query_value"])): int(row["found_count"]) for _, row in queries.iterrows()}


def _found_values(dadata: pd.DataFrame) -> set[tuple[str, str]]:
    """Return (kind, value) pairs from data.inn/data.ogrn of found parties."""
    found: set[tuple[str, str]] = set()
    for kind in ("inn", "ogrn"):
        col = f"data.{kind}"
        if col in dadata.columns:
            for value in dadata[col].dropna():
                found.add((kind, str(value)))
    return found


def _finder_count(kind: str, value: str, ctx: Context) -> int | None:
    """Return the max found_count of queries that found this value, or None."""
    dadata = ctx.dadata
    if dadata.empty or f"data.{kind}" not in dadata.columns:
        return None
    mask = dadata[f"data.{kind}"] == value
    hits: list[int] = []
    for _, row in dadata[mask.fillna(value=False)].iterrows():
        count = ctx.counts.get((row["query_type"], str(row["query_value"])))
        if count is not None:
            hits.append(count)
    return max(hits) if hits else None


def found_by_kind(value: object, kind: str, ctx: Context) -> object:
    """Return the honest found_count for one value (see ALGORITHM.md, section 4)."""
    normalized = normalize_key(value)
    if normalized is None:
        return pd.NA
    key = (kind, normalized)
    if key not in ctx.counts:
        return pd.NA
    count = ctx.counts[key]
    if count > 0:
        return count
    if key in ctx.found_values:
        return _finder_count(kind, normalized, ctx) or pd.NA
    return count


def _candidates_by_rn(dadata: pd.DataFrame) -> dict[int, pd.DataFrame]:
    """Group dadata rows by raw_row_number."""
    if dadata.empty or "raw_row_number" not in dadata.columns:
        return {}
    return {cast("int", rn): group for rn, group in dadata.groupby("raw_row_number", sort=False)}


def _match_flags(raw: pd.DataFrame, by_rn: dict[int, pd.DataFrame]) -> tuple[list[object], list[object]]:
    """Compute inn_ogrn_match / kpp_matches for each raw row."""
    inn_matches: list[object] = []
    kpp_matches: list[object] = []
    for _, row in raw.iterrows():
        rn = cast("int", row.name) + 2
        candidates = by_rn.get(rn)
        inn = normalize_key(row.get("inn"))
        ogrn = normalize_key(row.get("ogrn"))
        kpp = normalize_key(row.get("kpp"))
        if candidates is None or candidates.empty:
            inn_matches.append(pd.NA)
            kpp_matches.append(pd.NA)
            continue
        if ogrn is None:
            inn_matches.append(pd.NA)
        else:
            inn_matches.append(
                any((r.get("data.inn") == inn) and (r.get("data.ogrn") == ogrn) for _, r in candidates.iterrows())
            )
        kpp_matches.append(any(r.get("data.kpp") == kpp for _, r in candidates.iterrows()) if kpp else pd.NA)
    return inn_matches, kpp_matches


def _is_true(value: object) -> bool:
    """Return True for a non-empty truthy value (pd.NA -> False)."""
    return bool(value) if pd.notna(value) else False


def _select_dadata_rows(base: dict[str, Any], candidates: pd.DataFrame | None) -> pd.DataFrame | None:
    """Select dadata rows by rules 1/2 (docs/ALGORITHM.md, section 4)."""
    if candidates is None or candidates.empty:
        return candidates
    inn = normalize_key(base.get("inn"))
    ogrn = normalize_key(base.get("ogrn"))
    kpp = normalize_key(base.get("kpp"))

    def rule1(r: pd.Series) -> bool:
        return (
            (r.get("data.inn") == inn) and (ogrn is None or r.get("data.ogrn") == ogrn) and (r.get("data.kpp") == kpp)
        )

    def rule2(r: pd.Series) -> bool:
        return (r.get("data.inn") == inn) and (ogrn is None or r.get("data.ogrn") == ogrn)

    if _is_true(base["kpp_matches"]):
        return candidates[candidates.apply(rule1, axis=1)]
    total = (0 if pd.isna(base["found_by_inn"]) else int(base["found_by_inn"])) + (
        0 if pd.isna(base["found_by_ogrn"]) else int(base["found_by_ogrn"])
    )
    if total > 0:
        return candidates[candidates.apply(rule2, axis=1)]
    return candidates.iloc[0:0]


def _service_fields(row: pd.Series) -> dict[str, Any]:
    """query_type/query_value and validity flags of one raw row."""
    fields: dict[str, Any] = {"is_inn_valid": row.get("is_inn_valid"), "is_kpp_valid": row.get("is_kpp_valid")}
    fields["query_type"] = fields["query_value"] = None
    for kind in ("inn", "ogrn"):
        value = normalize_key(row.get(kind))
        if value is not None and validate_key(kind, value):
            fields["query_type"], fields["query_value"] = kind, value
            break
    return fields


def _clean(value: object) -> object:
    """Turn pandas NA/NaN into a real empty cell (None)."""
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    return value


def _project(
    base: dict[str, Any],
    row: pd.Series,
    source_columns: list[str],
    drow: pd.Series | None,
    settings: Settings,
) -> dict[str, Any]:
    """
    Build one comparison row.

    Order: source-sheet columns (prefixed raw_) -> service flags -> fields
    from config.yaml (plain text, no conversions). `found_by_ogrn` and
    `inn_ogrn_match` are omitted entirely when the source sheet has no `ogrn`.
    """
    out: dict[str, Any] = {}
    for col in source_columns:
        out[RAW_PREFIX + str(col)] = _clean(row.get(col))
    for column in settings.service_columns(has_ogrn="ogrn" in source_columns):
        out[column] = _clean(base.get(column))
    for selector, column in settings.fields.items():
        out[column] = _clean(drow.get(selector)) if drow is not None else None
    return out


def build_comparison(
    raw: pd.DataFrame,
    queries: pd.DataFrame,
    dadata: pd.DataFrame,
    settings: Settings,
) -> pd.DataFrame:
    """Build the comparison sheet (see docs/ALGORITHM.md, section 4)."""
    raw = raw.copy()
    dadata = dadata.copy()
    for col in DADATA_KEY_COLUMNS:
        if col in dadata.columns:
            dadata[col] = dadata[col].map(normalize_key)

    ctx = Context(
        counts=_queries_counts(queries),
        found_values=_found_values(dadata),
        by_rn=_candidates_by_rn(dadata),
        data_columns=[col for col in dadata.columns if col.startswith("data.")],
        dadata=dadata,
    )
    inn_ogrn_match, kpp_matches = _match_flags(raw, ctx.by_rn)
    row_numbers = raw_row_numbers(raw)
    source_columns = [str(col) for col in raw.columns]

    rows: list[dict[str, Any]] = []
    for idx, (_, row) in enumerate(raw.iterrows()):
        base: dict[str, Any] = {"raw_row_number": int(row_numbers.iloc[idx])}
        for col in source_columns:
            base[col] = row.get(col)
        base["found_by_inn"] = found_by_kind(row.get("inn"), "inn", ctx)
        base["found_by_ogrn"] = found_by_kind(row.get("ogrn"), "ogrn", ctx)
        base["inn_ogrn_match"] = inn_ogrn_match[idx]
        base["kpp_match"] = kpp_matches[idx]
        base["kpp_matches"] = kpp_matches[idx]
        base.update(_service_fields(row))

        selected = _select_dadata_rows(base, ctx.by_rn.get(int(base["raw_row_number"])))
        if selected is None or selected.empty:
            rows.append(_project(base, row, source_columns, None, settings))
            continue
        # dedupe by data.hid *before* projection
        selected = _dedupe_hid(selected)
        rows.extend(_project(base, row, source_columns, drow, settings) for _, drow in selected.iterrows())

    return pd.DataFrame(rows, columns=list(settings.columns(source_columns)))


def _dedupe_hid(dadata: pd.DataFrame) -> pd.DataFrame:
    """Drop duplicate parties by data.hid, keeping rows without it."""
    if dadata.empty or "data.hid" not in dadata.columns:
        return dadata
    has_hid = dadata["data.hid"].notna()
    return pd.concat(
        [dadata[~has_hid], dadata[has_hid].drop_duplicates(subset=["data.hid"])],
        ignore_index=True,
    )
