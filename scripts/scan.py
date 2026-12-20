"""Fail on new findings, allowing only the exact placeholder lines in our template."""

import json
import subprocess
from pathlib import Path

template = ".streamlit/secrets.example.toml"
allowed = {
    'cookie_secret = "REPLACE_PRIVATE_RANDOM_VALUE"',
    'client_secret = "REPLACE_OIDC_CLIENT_SECRET"',
    'database_url = "postgresql://APP_LOGIN:PASSWORD@HOST:5432/DATABASE?sslmode=verify-full&sslrootcert=system"',
}


def main():
    report = json.loads(
        subprocess.check_output(
            ["detect-secrets", "scan", "--exclude-files", r"^scripts/scan\.py$"]
        )
    )
    issues = 0
    for name, items in report["results"].items():
        for item in items:
            number = item["line_number"]
            if (
                name == template
                and Path(name).read_text().splitlines()[number - 1] in allowed
            ):
                continue
            issues += 1
            print(name, number, item["type"])
    print(f"Unresolved credential findings: {issues}")
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
