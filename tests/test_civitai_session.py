"""Проверки переходов входа без доступа к реальным аккаунтам."""

import json
from types import SimpleNamespace

from promptexplorer.ui.dialogs.civitai_browser import CivitaiBrowserDialog, native_export_script


def state():
    messages, urls, accepted = [], [], []
    return (
        SimpleNamespace(
            _closed=False,
            _running=True,
            image_id=123,
            source_url="https://civitai.com/images/123",
            origin="https://civitai.com",
            draft=None,
            _stop=messages.append,
            view=SimpleNamespace(setUrl=lambda url: urls.append(url.toString())),
            accept=lambda: accepted.append(True),
        ),
        messages,
        urls,
        accepted,
    )


def test_no_session_requests_login():
    obj, messages, urls, accepted = state()
    CivitaiBrowserDialog._result(obj, '{"login":true}')
    assert "Войдите" in messages[0]
    assert "/login?" in urls[0]
    assert not accepted


def test_session_import_accepts_only_requested_image():
    for ident in (123, 124):
        obj, messages, urls, accepted = state()
        record = {"id": ident, "meta": {"prompt": "forest", "steps": 30}}
        CivitaiBrowserDialog._result(obj, json.dumps({"record": record}))
        assert bool(accepted) == (ident == 123)
        if ident == 123:
            assert obj.draft.positive == "forest"
        else:
            assert "другого арта" in messages[0]


def test_cancel_ignores_late_browser_response():
    obj, messages, urls, accepted = state()
    obj._closed = True
    CivitaiBrowserDialog._result(obj, '{"login":true}')
    assert not messages and not urls and not accepted


def test_native_script_uses_session_and_does_not_read_cookies():
    script = native_export_script()
    assert "/api/auth/session" in script
    assert "document.cookie" not in script
    assert "__PROMPTEXPLORER_NATIVE__=true" in script
