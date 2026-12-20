"""Only accept claims from Streamlit's validated OIDC session."""

import time
from dataclasses import dataclass

import psycopg
from psycopg.conninfo import conninfo_to_dict


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str
    expiry: float


def identify(claims, expected_issuer):
    if not claims.is_logged_in:
        return None
    issuer = claims.get("iss")
    sub = claims.get("sub")
    exp = claims.get("exp")
    if (
        not isinstance(issuer, str)
        or not issuer.startswith("https://")
        or issuer != expected_issuer
        or len(issuer) > 500
        or not isinstance(sub, str)
        or not 1 <= len(sub) <= 255
        or not isinstance(exp, (int, float))
        or not time.time() < exp < float("inf")
    ):
        raise ValueError("ERR_AUTH")
    return Identity(issuer, sub, exp)


def secure_dsn(dsn):
    try:
        config = conninfo_to_dict(dsn)
    except (psycopg.Error, TypeError, ValueError):
        return False
    return (
        config.get("sslmode") == "verify-full"
        and bool(config.get("host"))
        and "/" not in str(config["host"])
        and bool(config.get("user"))
        and bool(config.get("dbname"))
    )
