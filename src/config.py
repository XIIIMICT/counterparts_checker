"""Project configuration: paths and constants."""

from pathlib import Path

#: Project root (parent of src/).
PROJECT_ROOT = Path(__file__).resolve().parents[1]

#: Folder with source spreadsheets (default for a run without --file).
DATA_DIR = PROJECT_ROOT / "data"

#: YAML file with all settings (accounts, sheets, fields).
CONFIG_FILE = PROJECT_ROOT / "config.yaml"

#: Extensions the CLI accepts (read as text, written back as .xlsx).
SOURCE_EXTENSIONS = (".xlsx", ".xlsb", ".csv")

#: Output extension: everything is written as an .xlsx workbook.
OUTPUT_EXTENSION = ".xlsx"

#: Canonical internal sheet keys (mapped to final names via config.yaml).
RAW_SHEET = "raw"
QUERIES_SHEET = "queries"
DADATA_SHEET = "dadata"
COMPARISON_SHEET = "comparison"

#: Stale sheets removed on rewrite.
STALE_SHEETS = ("for_dadata", "INN", "OGRN", "to_find")

#: Maximum requests per second to DaData.
RPS = 10

#: Result limit for a findById request (maximum DaData API allows for party — 300).
FIND_COUNT = 300

#: DaData suggestions API and request timeout (seconds).
DADATA_BASE_URL = "https://suggestions.dadata.ru/suggestions/api/4_1/rs/"
DADATA_TIMEOUT = 10

#: TLS verification is disabled: production traffic goes through a corporate
#: MITM proxy / private CA that is not in certifi's bundle, so the default
#: verification fails with `CERTIFICATE_VERIFY_FAILED`. Set to True (or a CA
#: bundle path / ssl.SSLContext) here if the environment's trust store is fixed.
DADATA_VERIFY: bool = False

#: Raw key columns participating in query building: query type -> column.
QUERY_COLUMNS: dict[str, str] = {"inn": "inn", "ogrn": "ogrn"}

#: HTTP statuses meaning the account cannot serve requests (no quota, bad token).
ACCOUNT_ERROR_STATUSES = frozenset({401, 402, 403})

#: Raw key lengths.
INN_MAX_LEN = 12
OGRN_MAX_LEN = 15
KPP_LEN = 9

#: Table style applied to written sheets.
TABLE_STYLE = "TableStyleMedium2"
