"""Streamlit-level checks without calls to any external service."""

from streamlit.testing.v1 import AppTest

from src.market import Batch, Market


def test_guest_fails_closed(monkeypatch):
    monkeypatch.setattr(Market, "read", lambda *a, **kw: Batch({}, error="HTTP 403"))
    app = AppTest.from_file("../app.py", default_timeout=20).run()
    assert not app.exception and "403" in app.error[0].value
    assert not app.metric
    app.segmented_control(key="page").set_value("我的持倉").run()
    assert "需要登入" in app.info[0].value and not app.exception
    assert not app.get("download_button")
    app.segmented_control(key="page").set_value("設定").run()
    assert not app.exception and not app.get("download_button")


def test_legacy_entry():
    app = AppTest.from_file("../legacy/app.py", default_timeout=20).run()
    assert not app.exception and app.metric[0].value == "90,452.26"
    app.button(key="copy").click().run()
    assert not app.exception and app.session_state["has_b"]
