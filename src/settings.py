"""Loading and validating config.yaml: accounts, sheet names, field mapping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from yaml12 import read_yaml

from config import CONFIG_FILE

#: Canonical sheet keys (the names used internally by the pipeline).
SHEET_KEYS = ("raw", "queries", "dadata", "comparison")

#: Prefix for every column copied from the source sheet into comparison.
RAW_PREFIX = "raw_"

#: Service columns of `comparison`, in output order (after the raw_* block,
#: before the DaData fields from config.yaml).
SERVICE_COLUMNS = (
    "query_type",
    "query_value",
    "is_inn_valid",
    "is_kpp_valid",
    "found_by_inn",
    "found_by_ogrn",
    "inn_ogrn_match",
    "kpp_match",
)

#: Service columns that are omitted when the source sheet has no `ogrn` column.
OGRN_SERVICE_COLUMNS = frozenset({"found_by_ogrn", "inn_ogrn_match"})


@dataclass(frozen=True)
class Settings:
    """Parsed config.yaml."""

    accounts: list[dict[str, Any]]
    sheets: dict[str, str]
    fields: dict[str, str]

    @property
    def comparison_sheet(self) -> str:
        """Final name of the comparison sheet (never empty)."""
        return self.sheets["comparison"]

    def raw_columns(self, source_columns: list[str]) -> tuple[str, ...]:
        """Source-sheet columns prefixed with `raw_` (keys included)."""
        return tuple(RAW_PREFIX + str(col) for col in source_columns)

    def service_columns(self, has_ogrn: bool) -> tuple[str, ...]:
        """Service columns for this source (ogrn-dependent ones are skipped)."""
        if has_ogrn:
            return SERVICE_COLUMNS
        return tuple(col for col in SERVICE_COLUMNS if col not in OGRN_SERVICE_COLUMNS)

    def columns(self, source_columns: list[str]) -> tuple[str, ...]:
        """Full ordered column list of the comparison sheet."""
        return (
            *self.raw_columns(source_columns),
            *self.service_columns("ogrn" in source_columns),
            *self.fields.values(),
        )


def _parse_accounts(data: object) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        message = "config.yaml: expected a mapping"
        raise TypeError(message)
    entries = data.get("accounts")
    if not isinstance(entries, list) or not entries:
        message = "config.yaml: expected a non-empty `accounts` list"
        raise ValueError(message)
    result: list[dict[str, Any]] = []
    for position, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            message = f"config.yaml: bad account #{position}: expected a mapping with `token`"
            raise TypeError(message)
        token = entry.get("token")
        if not isinstance(token, str) or not token.strip():
            message = f"config.yaml: bad account #{position}: expected a non-empty `token`"
            raise ValueError(message)
        secret_value = entry.get("secret")
        secret = str(secret_value).strip() if secret_value is not None else None
        result.append(
            {
                "name": str(entry.get("name") or f"account-{position}"),
                "token": token.strip(),
                "secret": secret or None,
            }
        )
    return result


def _parse_sheets(data: dict[str, Any]) -> dict[str, str]:
    sheets = data.get("sheets")
    if not isinstance(sheets, dict):
        message = "config.yaml: expected a `sheets` mapping"
        raise TypeError(message)
    result: dict[str, str] = {}
    for key in SHEET_KEYS:
        value = sheets.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            result[key] = ""  # empty => sheet is not needed
        elif isinstance(value, str):
            result[key] = value.strip()
        else:
            message = f"config.yaml: sheets.{key} must be a string or empty"
            raise TypeError(message)
    if not result["comparison"]:
        message = "config.yaml: sheets.comparison cannot be empty"
        raise ValueError(message)
    names = [name for name in result.values() if name]
    if len(names) != len(set(names)):
        message = "config.yaml: sheet names must be unique"
        raise ValueError(message)
    return result


def _parse_fields(data: dict[str, Any]) -> dict[str, str]:
    fields = data.get("fields")
    if not isinstance(fields, dict) or not fields:
        message = "config.yaml: expected a non-empty `fields` mapping"
        raise ValueError(message)
    result: dict[str, str] = {}
    for selector, column in fields.items():
        if not isinstance(selector, str) or not selector.strip():
            message = "config.yaml: field selectors must be non-empty strings"
            raise ValueError(message)
        if not isinstance(column, str) or not column.strip():
            message = f"config.yaml: bad column name for {selector!r}"
            raise ValueError(message)
        col = column.strip()
        if col in SERVICE_COLUMNS:
            message = f"config.yaml: column {col!r} is a reserved service column"
            raise ValueError(message)
        if col.startswith(RAW_PREFIX):
            message = f"config.yaml: column {col!r} uses the reserved {RAW_PREFIX!r} prefix"
            raise ValueError(message)
        result[selector.strip()] = col
    if len(set(result.values())) != len(result):
        message = "config.yaml: field column names must be unique"
        raise ValueError(message)
    return result


def parse_settings(data: object) -> Settings:
    """Validate parsed YAML and return the settings."""
    if not isinstance(data, dict):
        message = "config.yaml: expected a mapping"
        raise TypeError(message)
    return Settings(
        accounts=_parse_accounts(data),
        sheets=_parse_sheets(data),
        fields=_parse_fields(data),
    )


def load_settings(path: Path | None = None) -> Settings:
    """Load config.yaml (default: CONFIG_FILE in the project root)."""
    path = path or CONFIG_FILE
    if not path.exists():
        message = "Config file not found: " + str(path)
        raise FileNotFoundError(message)
    return parse_settings(read_yaml(path))
