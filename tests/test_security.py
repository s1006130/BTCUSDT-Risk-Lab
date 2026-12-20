import time
from types import SimpleNamespace

import pytest

from src.auth import Identity, identify, secure_dsn
from src.persistence import Repository, StorageError, safe_csv


class Claims(dict):
    is_logged_in = True


def test_claims():
    claims = Claims(
        iss="https://example.invalid",
        sub="stable",
        email="name",
        exp=time.time() + 3600,
    )
    ident = identify(claims, claims["iss"])
    claims["email"] = "changed"
    assert identify(claims, claims["iss"]) == ident
    with pytest.raises(ValueError):
        identify(claims, "https://other.invalid")
    claims["exp"] = 0
    with pytest.raises(ValueError):
        identify(claims, claims["iss"])
    assert identify(SimpleNamespace(is_logged_in=False), "") is None


def test_tls():
    base = "postgresql://app@example.invalid/db"
    assert secure_dsn(base + "?sslmode=verify-full")
    for suffix in ("", "?sslmode=disable", "?sslmode=require"):
        assert not secure_dsn(base + suffix)


@pytest.mark.parametrize(
    "payload", ["=1+1", " +cmd", "-5", "\r\t@foo", "\n=2", "＋foo"]
)
def test_export(payload):
    data = safe_csv([dict(notes=payload, owner_id="secret-id")]).decode("utf-8-sig")
    assert "secret-id" not in data and "'" + payload in data


def test_db_fault():
    repo = Repository(
        "host=/nonexistent_lab_socket dbname=invalid user=unit",
        Identity("https://id.invalid", "user", time.time() + 60),
    )
    with pytest.raises(StorageError, match="^ERR_DB$"):
        repo.positions()
