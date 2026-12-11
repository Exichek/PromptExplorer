"""Локальная очередь импорта и ограниченный протокол Chrome Native Messaging."""

import io
import json
import os
import struct
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from .civitai import MAX_IMPORT_BYTES, image_link, parse_import
from .paths import app_data_dir

HOST_NAME = "com.exichek.promptexplorer"
EXTENSION_ID = "kkbhkeceanmfplhmadblkalcfgikcioh"
ORIGIN = f"chrome-extension://{EXTENSION_ID}/"
MAX_QUEUED = 20


def inbox_path(directory: str | Path) -> Path:
    return Path(directory) / "browser-inbox"


def chrome_host_configuration(bundle: str | Path) -> tuple[Path, dict]:
    """Проверить комплект и сформировать регистрацию ровно одного расширения."""
    import base64
    import hashlib

    bundle = Path(bundle).resolve()
    extension = bundle / "browser-extension"
    executable = extension / "PromptExplorerBrowserHost/PromptExplorerBrowserHost.exe"
    if not executable.is_file():
        raise OSError("Не найден компонент связи. Распакуйте готовый архив приложения целиком.")
    manifest = json.loads((extension / "chrome/manifest.json").read_text(encoding="utf-8"))
    key = base64.b64decode(manifest["key"], validate=True)
    digest = hashlib.sha256(key).hexdigest()[:32]
    actual_id = "".join(chr(97 + int(char, 16)) for char in digest)
    if actual_id != EXTENSION_ID:
        raise ValueError("Идентификатор расширения отличается от ожидаемого.")
    return extension / "chrome", {
        "name": HOST_NAME,
        "description": "Передача арта в PromptExplorer",
        "path": str(executable),
        "type": "stdio",
        "allowed_origins": [ORIGIN],
    }


def register_chrome_host(bundle: str | Path, directory: str | Path) -> Path:
    """Подключить встроенный компонент по явному запросу текущего пользователя Windows."""
    if sys.platform != "win32":
        raise OSError("Автоматическая настройка этой версии доступна для Windows и Google Chrome.")
    import winreg

    extension, configuration = chrome_host_configuration(bundle)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "chrome-native-host.json"
    temporary = directory / f"{uuid4().hex}.tmp"
    try:
        temporary.write_text(json.dumps(configuration, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}"
    ) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(path.resolve()))
        winreg.SetValueEx(key, "DataDirectory", 0, winreg.REG_SZ, str(directory.resolve()))
    return extension


def bridge_data_directory():
    """Использовать папку выбранной коллекции, зарегистрированную самим приложением."""
    if os.getenv("PROMPTEXPLORER_DATA_DIR"):
        return app_data_dir()
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Google\Chrome\NativeMessagingHosts\{HOST_NAME}",
            ) as key:
                value, _ = winreg.QueryValueEx(key, "DataDirectory")
                if isinstance(value, str) and Path(value).is_absolute():
                    return value
        except OSError:
            pass
    return app_data_dir()


def validate_record(record: object) -> dict:
    """Принять только данные одной картинки с согласованным ID и источником Civitai."""
    if not isinstance(record, dict):
        raise ValueError("Ожидаются данные одного арта.")
    if not isinstance(record.get("source_url"), str):
        raise ValueError("В данных отсутствует ссылка на исходный арт.")
    source, ident = image_link(record["source_url"])
    if isinstance(record.get("id"), bool) or str(record.get("id")) != str(ident):
        raise ValueError("Номер арта не совпадает с исходной ссылкой.")
    text = json.dumps(record, ensure_ascii=False, allow_nan=False)
    if len(text.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("Данные арта превышают 2 МБ.")
    parse_import(text, source_url=source)
    return record


def enqueue(record: dict, directory: str | Path) -> Path:
    """Атомарно сохранить приватный черновик, не записывая его в библиотеку."""
    validate_record(record)
    inbox = inbox_path(directory)
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    if len(list(inbox.glob("*.json"))) >= MAX_QUEUED:
        raise ValueError("В очереди уже 20 артов. Откройте PromptExplorer и обработайте их.")
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
    destination = inbox / f"{uuid4().hex}.json"
    temporary = inbox / f"{uuid4().hex}.pending"
    try:
        with temporary.open("xb") as stream:
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise ValueError("Неполное сообщение браузера.")
        data.extend(chunk)
    return bytes(data)


def receive(stream):
    """Прочитать ровно одно ограниченное сообщение с бинарной длиной Chrome."""
    header = _read_exact(stream, 4)
    length = struct.unpack("=I", header)[0]
    if not 0 < length <= MAX_IMPORT_BYTES + 1024:
        raise ValueError("Недопустимый размер сообщения браузера.")
    try:
        message = json.loads(_read_exact(stream, length))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Некорректное сообщение браузера.") from exc
    if not isinstance(message, dict) or message.get("type") != "import":
        raise ValueError("Неизвестная команда расширения.")
    return message


def send(stream, value):
    payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("=I", len(payload)) + payload)
    stream.flush()


def serve(source, destination, origin, directory):
    """Проверить отправителя до чтения данных; ответить без содержимого промта."""
    try:
        if origin != ORIGIN:
            raise ValueError("Это расширение не имеет доступа к PromptExplorer.")
        message = receive(source)
        enqueue(message.get("record"), directory)
    except (ValueError, OSError, TypeError) as exc:
        send(destination, {"ok": False, "error": str(exc)})
        return 1
    send(destination, {"ok": True})
    return 0


def self_test():
    """Проверить бинарный обмен в отдельной временной очереди без браузера."""
    record = {
        "id": 123,
        "source_url": "https://civitai.com/images/123",
        "meta": {"prompt": "forest", "steps": 30},
    }
    data = io.BytesIO()
    send(data, {"type": "import", "record": record})
    data.seek(0)
    output = io.BytesIO()
    with tempfile.TemporaryDirectory() as folder:
        assert serve(data, output, ORIGIN, folder) == 0
        files = list(inbox_path(folder).glob("*.json"))
        assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8")) == record
    output.seek(0)
    length = struct.unpack("=I", output.read(4))[0]
    assert json.loads(output.read(length)) == {"ok": True}
    return 0


def main():
    if "--self-test" in sys.argv:
        return self_test()
    if os.name == "nt":
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
    origin = sys.argv[1] if len(sys.argv) > 1 else ""
    return serve(sys.stdin.buffer, sys.stdout.buffer, origin, bridge_data_directory())
