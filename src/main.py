"""CLI: process one or all .xlsx/.xlsb/.csv files (default: data/)."""

import argparse
import asyncio
from pathlib import Path

from accounts import Account, AccountPool, accounts_from_settings
from cache import QueryCache
from config import CONFIG_FILE, DATA_DIR, OUTPUT_EXTENSION, SOURCE_EXTENSIONS
from dadata_client import DaDataHttpClient
from excel import list_data_files, output_path
from pipeline import process_file
from settings import Settings, load_settings


def _client_factory(account: Account) -> DaDataHttpClient:
    """Build a real async DaData client for one account."""
    return DaDataHttpClient(token=account.token, secret=account.secret)


def resolve_output(path: Path, out: Path | None) -> Path:
    """
    Resolve the result path for one input file.

    - `out` is a directory (existing, or no suffix): put `<stem>.xlsx` into it.
    - `out` is a file path: use it as-is (forced to .xlsx).
    - no `out`: default — same stem, .xlsx extension (input .xlsx stays put).
    """
    default = output_path(path)
    if out is None:
        return default
    if out.is_dir() or out.suffix == "":
        out.mkdir(parents=True, exist_ok=True)
        return out / default.name
    if out.suffix.lower() != OUTPUT_EXTENSION:
        out = out.with_suffix(OUTPUT_EXTENSION)
    return out


async def _run(
    paths: list[Path],
    out: Path | None,
    pool: AccountPool,
    db_cache: QueryCache,
    settings: Settings,
) -> None:
    try:
        for path in paths:
            destination = resolve_output(path, out)
            summary = await process_file(path, destination, pool, db_cache, settings)
            print(f"{path.name}: " + ", ".join(f"{k}={v}" for k, v in summary.items()))
            if destination != path:
                print(f"  result -> {destination}")
            if pool.switches:
                print("  switched: " + ", ".join(pool.switches))
    finally:
        await pool.aclose()


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Normalize counterparties via DaData")
    parser.add_argument("--file", type=Path, help="Process one file (path relative to the current directory)")
    parser.add_argument(
        "--out",
        type=Path,
        help="Result .xlsx file, or a directory to put <stem>.xlsx into (default: next to the input)",
    )
    parser.add_argument("--all", action="store_true", help="Process all .xlsx/.xlsb/.csv in data/ (default)")
    parser.add_argument("--config", type=Path, help=f"YAML settings (default: {CONFIG_FILE.name})")
    args = parser.parse_args(argv)

    try:
        settings = load_settings(args.config)
    except (OSError, TypeError, ValueError) as exc:
        print("Config error: " + str(exc))
        return 1

    # `data/` is only the default directory for the no-flag run; --file is
    # resolved relative to the current working directory (argparse already did).
    paths = [args.file] if args.file else list_data_files()
    if not paths:
        print("No " + "/".join(SOURCE_EXTENSIONS) + " files in data/")
        return 1
    missing = [p for p in paths if not p.is_file()]
    if missing:
        print("File(s) not found: " + ", ".join(str(p) for p in missing))
        return 1
    pool = AccountPool(accounts_from_settings(settings.accounts), _client_factory)
    print("Accounts: " + ", ".join(pool.names))
    # cache sits next to the first input file, or in the project root for the default run
    cache_path = (paths[0] if args.file else DATA_DIR).parent / "cache.sqlite"
    with QueryCache(cache_path) as db_cache:
        asyncio.run(_run(paths, args.out, pool, db_cache, settings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
