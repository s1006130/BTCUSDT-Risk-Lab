import os

import streamlit as st

from src.auth import identify, secure_dsn
from src.domain import MESSAGES
from src.persistence import Repository, StorageError
from ui.common import S


def logout():
    S.clear()
    st.logout()


def session():
    try:
        auth = st.secrets["auth"]
        lab = st.secrets["lab"]
        issuer = lab["issuer"]
        dsn = os.environ.get("LAB_DATABASE_URL") or lab["database_url"]
        ready = all(
            auth[k] and "REPLACE" not in auth[k]
            for k in (
                "cookie_secret",
                "client_id",
                "client_secret",
                "redirect_uri",
                "server_metadata_url",
            )
        )
        ready = (
            ready
            and secure_dsn(dsn)
            and auth["server_metadata_url"].startswith("https://")
            and (
                auth["redirect_uri"].startswith("https://")
                or auth["redirect_uri"].startswith("http://localhost:")
            )
        )
    except (FileNotFoundError, KeyError, TypeError, AttributeError):
        ready = False
    identity = None
    if ready:
        try:
            identity = identify(st.user, issuer)
        except ValueError:
            S.clear()
            st.warning("登入資料無效或已過期")
            if st.button("清除登入"):
                logout()
            return None
    fingerprint = (identity.issuer, identity.subject) if identity else None
    if S.get("_account") != fingerprint:
        S.clear()
        S._account = fingerprint
    if not ready:
        st.button(
            "登入未設定",
            disabled=True,
            icon=":material/lock:",
            help="需設定 OIDC 與 TLS PostgreSQL",
        )
        return None
    if not identity:
        if st.button("登入", icon=":material/login:"):
            st.login()
        return None
    if st.button("登出", icon=":material/logout:"):
        logout()
    repo = Repository(dsn, identity)
    if "watch" not in S:
        try:
            saved = repo.watch()
            if saved:
                S.watch = saved
        except StorageError:
            st.warning(MESSAGES["ERR_DB"])
            return None
    return repo
