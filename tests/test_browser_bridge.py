"""Проверки протокола расширения, очереди и передачи в редактор без реального Chrome."""

import base64
import hashlib
import io
import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from promptexplorer.browser_bridge import (
    EXTENSION_ID,
    MAX_QUEUED,
    ORIGIN,
    enqueue,
    inbox_path,
    receive,
    send,
    serve,
)

RECORD = {
    "id": 123,
    "source_url": "https://civitai.red/images/123",
    "meta": {"prompt": "лес, forest", "steps": 30, "seed": "9223372036854775807"},
}


def test_native_protocol_preserves_data_and_returns_no_prompt(tmp_path):
    source, result = io.BytesIO(), io.BytesIO()
    send(source, {"type": "import", "record": RECORD})
    source.seek(0)
    assert serve(source, result, ORIGIN, tmp_path) == 0
    result.seek(0)
    size = struct.unpack("=I", result.read(4))[0]
    assert json.loads(result.read(size)) == {"ok": True}
    files = list(inbox_path(tmp_path).glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text(encoding="utf-8")) == RECORD
    assert not list(inbox_path(tmp_path).glob("*.pending"))


def test_wrong_origin_rejected_before_reading(tmp_path):
    class Forbidden:
        def read(self, size):
            pytest.fail("Нельзя читать данные неизвестного расширения")

    output = io.BytesIO()
    assert serve(Forbidden(), output, "chrome-extension://other/", tmp_path) == 1
    assert not inbox_path(tmp_path).exists()


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"ab",
        struct.pack("=I", 0),
        struct.pack("=I", 4_000_000),
        struct.pack("=I", 20) + b"{}",
        struct.pack("=I", 2) + b"[]",
    ],
)
def test_invalid_native_frames_rejected(data):
    with pytest.raises(ValueError):
        receive(io.BytesIO(data))


@pytest.mark.parametrize(
    "record",
    [
        None,
        {},
        {**RECORD, "id": 124},
        {**RECORD, "source_url": "file:///test"},
        {**RECORD, "source_url": None},
    ],
)
def test_invalid_record_never_enters_queue(tmp_path, record):
    output, source = io.BytesIO(), io.BytesIO()
    send(source, {"type": "import", "record": record})
    source.seek(0)
    assert serve(source, output, ORIGIN, tmp_path) == 1
    assert not list(tmp_path.rglob("*.json"))


def test_queue_has_bounded_capacity(tmp_path):
    for _ in range(MAX_QUEUED):
        enqueue(RECORD, tmp_path)
    with pytest.raises(ValueError, match="20"):
        enqueue(RECORD, tmp_path)
    assert len(list(inbox_path(tmp_path).glob("*.json"))) == MAX_QUEUED


def test_extension_identity_and_runtime_match_source():
    root = Path(__file__).parents[1]
    manifest = json.loads(
        (root / "browser-extension/chrome/manifest.json").read_text(encoding="utf-8")
    )
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    assert "".join(chr(97 + int(ch, 16)) for ch in digest) == EXTENSION_ID
    assert set(manifest["permissions"]) == {"activeTab", "scripting", "nativeMessaging"}
    assert "cookies" not in manifest["permissions"] and "host_permissions" not in manifest
    assert (root / "browser-extension/chrome/export-runtime.js").read_bytes() == (
        root / "src/promptexplorer/resources/civitai_export.js"
    ).read_bytes()


def test_extension_worker_logic_without_browser():
    node = shutil.which("node")
    if not node:
        pytest.skip("Для проверки JavaScript нужен Node.js.")
    result = subprocess.run(
        [node, "--test", str(Path(__file__).with_name("chrome_extension.test.cjs"))],
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout.decode(errors="replace") + result.stderr.decode(
        errors="replace"
    )
