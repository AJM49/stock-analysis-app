"""Fetch and validate SEC data without any database credentials."""
import argparse
from datetime import UTC, date, datetime
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import requests

from valuation.sec_cash_flow import AAPL_URL, select_aapl_cash_flow
from valuation.sec_import import SecImport, read_sec_import
from valuation.sec_eps import EPSImport, read_aapl_eps_import, select_aapl_eps


def run_import(price_date: date, user_agent: str, output: Path | None, *, eps: bool = False) -> str:
    now = datetime.now(UTC)
    if not user_agent.strip() or "@" not in user_agent or "\r" in user_agent or "\n" in user_agent:
        raise ValueError("Set SEC_USER_AGENT to the project name and a monitored contact email.")
    if price_date > now.date():
        raise ValueError("The price date cannot be in the future.")

    response = requests.get(
        AAPL_URL, headers={"User-Agent": user_agent, "Accept": "application/json"}, timeout=(5, 20)
    )
    response.raise_for_status()
    payload = response.json()
    if eps:
        snapshot = select_aapl_eps(payload, price_date)
        if snapshot is None:
            raise ValueError("No unambiguous full-year SEC diluted EPS for the price date.")
        artifact = EPSImport(price_date, now, snapshot)
        read_artifact = read_aapl_eps_import
    else:
        snapshot = select_aapl_cash_flow(payload, price_date) if isinstance(payload, dict) else None
        if snapshot is None:
            raise ValueError("No complete SEC cash-flow and shares record for the price date.")
        artifact = SecImport(price_date, now, snapshot)
        read_artifact = read_sec_import
    if output is None:
        return json.dumps(artifact.export(), indent=2)

    if output.is_file():
        old = read_artifact(output, now=now)
        if snapshot == old.snapshot:
            return "Unchanged: this SEC snapshot has already been exported."
        if (snapshot.period_end, snapshot.filed) <= (old.snapshot.period_end, old.snapshot.filed):
            raise ValueError("Refusing to replace the existing artifact with an older or conflicting filing.")

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as target:
            tmp = Path(target.name)
            json.dump(artifact.export(), target, indent=2)
            target.write("\n")
        read_artifact(tmp, now=now)  # Validate the exact bytes before publishing.
        os.replace(tmp, output)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return f"Prepared {output}: AAPL filing period ended {snapshot.period_end}."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--price-date", required=True, type=date.fromisoformat,
                        help="Trading date of the close used for valuation (YYYY-MM-DD).")
    parser.add_argument("--output", type=Path,
                        help="Save a reviewable JSON artifact. Omit to preview only.")
    parser.add_argument("--eps", action="store_true",
                        help="Export full-year diluted EPS instead of cash flow.")
    args = parser.parse_args()
    try:
        print(run_import(args.price_date, os.getenv("SEC_USER_AGENT", ""), args.output, eps=args.eps))
    except requests.HTTPError as error:
        code = error.response.status_code if error.response is not None else "unknown"
        print(f"SEC request refused or failed (HTTP {code}). Existing data unchanged.", file=sys.stderr)
        return 1
    except (requests.RequestException, OSError, KeyError, TypeError, ValueError) as error:
        print(f"Import failed: {error}. Existing data unchanged.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
