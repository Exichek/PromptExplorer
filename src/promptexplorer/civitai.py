"""Разобрать ссылку, JSON и Copy All Civitai без зависимости от интерфейса."""

import json
import math
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .metadata import write_metadata

MAX_IMPORT_BYTES = 2 * 1024 * 1024
SITE_HOSTS = {"civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"}
MEDIA_HOSTS = {"image.civitai.com", "image.civitai.red"}


def read_import_file(path: str | Path) -> str:
    """Прочитать ограниченный UTF-8 JSON, не меняя библиотеку и не обращаясь к сети."""
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_IMPORT_BYTES + 1)
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError("Файл JSON слишком большой: допускается до 2 МБ.")
    try:
        text = data.decode("utf-8-sig")
        raw = _load_json(text)
    except UnicodeError as exc:
        raise ValueError("Сохраните JSON в кодировке UTF-8.") from exc
    if not isinstance(raw, dict):
        raise ValueError("Файл должен содержать JSON одной картинки.")
    parse_import(text)
    return text


def image_link(value: str) -> tuple[str, int]:
    """Проверить ссылку на конкретную картинку и убрать посторонние параметры."""
    try:
        url = urlsplit(value.strip())
        match = re.fullmatch(r"/images/([1-9]\d*)/?", url.path)
        if (
            url.scheme != "https"
            or url.hostname not in SITE_HOSTS
            or url.username
            or url.password
            or url.port not in (None, 443)
            or not match
        ):
            raise ValueError
    except ValueError as exc:
        raise ValueError(
            "Укажите HTTPS-ссылку Civitai вида https://civitai.com/images/123."
        ) from exc
    return f"https://{url.hostname}/images/{match[1]}", int(match[1])


def allowed_download(url: str) -> bool:
    """Разрешить сетевому загрузчику только HTTPS API и CDN Civitai."""
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and parts.hostname in SITE_HOSTS | MEDIA_HOSTS
            and not parts.username
            and not parts.password
            and parts.port in (None, 443)
            and (parts.hostname in MEDIA_HOSTS or parts.path.startswith("/api/v1/"))
        )
    except ValueError:
        return False


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


ALIASES = {
    "cfgscale": "cfg_scale",
    "clipskip": "clip_skip",
    "denoisingstrength": "denoise",
    "outputformat": "output_format",
    "aspectratio": "aspect_ratio",
    "hiresupscaler": "upscaler",
    "size": "size",
    **{
        key: key
        for key in (
            "workflow",
            "priority",
            "sampler",
            "steps",
            "seed",
            "denoise",
            "quantity",
            "upscaler",
        )
    },
}


def _scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("В метаданных встретилось некорректное число.")
    return str(value) if isinstance(value, (str, int, float)) else ""


@dataclass
class ImportedPrompt:
    """Черновик импорта: запись в библиотеке появится только после сохранения."""

    name: str = "Импорт с Civitai"
    positive: str = ""
    negative: str = ""
    model: str = ""
    lora: str = ""
    metadata: dict[str, str] = field(default_factory=dict)
    preview_url: str = ""
    preview: bytes | None = None
    warnings: list[str] = field(default_factory=list)
    source_data: dict = field(default_factory=dict, repr=False)

    def data(self) -> dict:
        return dict(
            name=self.name,
            type_name="",
            description="",
            positive=self.positive,
            negative=self.negative,
            model=self.model,
            lora=self.lora,
            metadata=dict(self.metadata),
        )


class _ClipboardMetadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.value = None

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "data-civitai-metadata" and value is not None:
                self.value = unquote(value)


def _load_json(text: str):
    try:
        return json.loads(text, parse_constant=lambda value: (_ for _ in ()).throw(ValueError()))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Не удалось прочитать JSON метаданных Civitai.") from exc


def _automatic(text: str) -> dict:
    """Прочитать текстовый Copy All в формате Automatic1111, включая кавычки."""
    lines = text.strip().splitlines()
    if not text.strip():
        raise ValueError("Буфер пуст. Скопируйте промт или Generation data → COPY ALL на сайте.")
    if re.fullmatch(r"https?://\S+", text.strip()):
        raise ValueError(
            "Это ссылка. Используйте вкладку «По ссылке» или скопируйте данные картинки."
        )
    parameter = re.compile(
        r"^\s*(?:Steps|Sampler|CFG\s*scale|Seed|Size|Model|Clip\s*skip|Denoising\s*strength|"
        r"Workflow|Priority|baseModel|process|outputFormat|aspectRatio)\s*:",
        re.IGNORECASE,
    )
    start = next((i for i, line in enumerate(lines) if parameter.match(line)), None)
    body = "\n".join(lines[:start] if start is not None else lines)
    parts = re.split(r"(?im)^\s*Negative prompt:\s*", body, maxsplit=1)
    result = {
        "prompt": parts[0].strip(),
        "negativePrompt": parts[1].strip() if len(parts) > 1 else "",
    }
    if start is None:
        return result
    # Запятая внутри строки JSON или скобок не разделяет параметры.
    tail = "\n".join(lines[start:])
    chunks, begin, depth, quoted, escaped = [], 0, 0, False, False
    for i, char in enumerate(tail):
        if escaped:
            escaped = False
        elif char == "\\" and quoted:
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            elif char in ",\n" and depth == 0:
                chunks.append(tail[begin:i])
                begin = i + 1
    chunks.append(tail[begin:])
    for chunk in chunks:
        key, sep, value = chunk.strip().partition(":")
        if not sep or not key.strip():
            continue
        value = value.strip()
        if value.startswith(('"', "[", "{")):
            value = _load_json(value)
        result[key.strip()] = value
    return result


def api_image(payload: dict, expected_id: int) -> dict:
    """Выбрать только запрошенную картинку, даже если API вернул другой результат."""
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Civitai вернул неожиданный ответ. Используйте Copy All.")
    for item in payload["items"]:
        if isinstance(item, dict) and str(item.get("id")) == str(expected_id):
            if item.get("type", "image") != "image":
                raise ValueError("Импорт поддерживает изображения, а не видео или аудио.")
            return item
    raise ValueError(
        "Изображение недоступно через публичный API. Откройте его на сайте и используйте Copy All."
    )


def resource_versions(item: dict) -> list[int]:
    """Найти версии ресурсов, которым REST API не передал имена."""
    meta = item.get("meta") or item
    result = []
    if not isinstance(meta, dict):
        return result
    resources = next((v for k, v in meta.items() if _key(k) == "civitairesources"), [])
    if not isinstance(resources, list):
        return result
    for resource in resources:
        if isinstance(resource, dict):
            if resource.get("name"):
                continue
            version = resource.get("modelVersionId")
            if isinstance(version, int) and not isinstance(version, bool) and version > 0:
                if version not in result:
                    result.append(version)
    return result


def _merge_resources(resources: list[dict], versions: dict[int, dict]) -> list[dict]:
    """Объединить старые имена/хеши и новые ID одного ресурса без дублирования."""
    result = []
    consumed = set()
    for resource in resources:
        version_id = resource.get("modelVersionId")
        if not isinstance(version_id, int) or isinstance(version_id, bool):
            continue
        version = versions.get(version_id, {})
        if not isinstance(version, dict):
            version = {}
        model = version.get("model")
        model = model if isinstance(model, dict) else {}
        files = version.get("files")
        files = files if isinstance(files, list) else []
        hashes = set()
        for file in files:
            if isinstance(file, dict) and isinstance(file.get("hashes"), dict):
                hashes.update(str(h).lower() for h in file["hashes"].values())
        merged = dict(resource)
        for i, old in enumerate(resources):
            if old is resource or old.get("modelVersionId"):
                continue
            same_name = old.get("name") and old.get("name") == model.get("name")
            same_hash = _scalar(old.get("hash")).lower() in hashes
            if same_name or same_hash:
                merged = {**old, **merged}
                consumed.add(i)
        result.append(merged)
    result.extend(
        r
        for i, r in enumerate(resources)
        if i not in consumed and not isinstance(r.get("modelVersionId"), int)
    )
    return result


def parse_import(
    text: str, *, html: str = "", source_url: str = "", versions: dict[int, dict] | None = None
) -> ImportedPrompt:
    """Сопоставить метаданные полям редактора, сохраняя нули и большие seed."""
    if len(text.encode("utf-8")) + len(html.encode("utf-8")) > MAX_IMPORT_BYTES:
        raise ValueError("Метаданные слишком большие: допускается до 2 МБ.")
    if html:
        parser = _ClipboardMetadata()
        parser.feed(html)
        if parser.value is not None:
            text = parser.value
    text = text.strip().lstrip("\ufeff").strip()
    if text.startswith(("{", "[")):
        try:
            raw = _load_json(text)
        except ValueError:
            # Скобки в начале промта могут задавать вес тега, а не объект JSON.
            if re.match(r'^(?:\{\s*["}]|\[\s*["{\]])', text):
                raise
            raw = _automatic(text)
    else:
        raw = _automatic(text)
    if not isinstance(raw, dict):
        raise ValueError("Ожидается объект метаданных одной картинки.")
    if "items" in raw:
        if source_url:
            raw = api_image(raw, image_link(source_url)[1])
        elif isinstance(raw["items"], list) and len(raw["items"]) == 1:
            raw = raw["items"][0]
        else:
            raise ValueError("В JSON должна быть ровно одна картинка.")
    if not isinstance(raw, dict):
        raise ValueError("Некорректная запись изображения.")
    meta = raw.get("meta", raw)
    if not isinstance(meta, dict) or not meta:
        raise ValueError(
            "Civitai не передал метаданные. Используйте Copy All на странице картинки."
        )
    if raw.get("type", "image") != "image" and "meta" in raw:
        raise ValueError("Импорт поддерживает только изображения.")
    result = ImportedPrompt(source_data=raw)
    if not source_url and isinstance(raw.get("source_url"), str):
        source_url = raw["source_url"]
    if not source_url and isinstance(raw.get("id"), int) and raw["id"] > 0:
        source_url = f"https://civitai.com/images/{raw['id']}"
    if source_url:
        source_url, ident = image_link(source_url)
        result.name = f"Civitai · {ident}"
        result.metadata["source_url"] = source_url
    result.preview_url = raw.get("url", "") if isinstance(raw.get("url", ""), str) else ""
    nested = []
    resources = []
    meaningful = False
    for key, value in meta.items():
        normalized = _key(key)
        if normalized in ("resources", "civitairesources"):
            if isinstance(value, list):
                resources.extend(r for r in value if isinstance(r, dict))
            continue
        if normalized in ("prompt", "negativeprompt", "model"):
            if normalized == "prompt":
                result.positive = _scalar(value)
            elif normalized == "negativeprompt":
                result.negative = _scalar(value)
            elif normalized == "model":
                result.model = _scalar(value)
            meaningful |= bool(_scalar(value))
            continue
        scalar = _scalar(value)
        if scalar:
            result.metadata[ALIASES.get(normalized, key)] = scalar
            meaningful = True
        elif value is not None and isinstance(value, (dict, list)):
            nested.append(key)
    if len(resources) > 256:
        raise ValueError("В одной картинке поддерживается не больше 256 записей ресурсов.")
    loras, seen = [], set()
    for resource in _merge_resources(resources, versions or {}):
        version_id = resource.get("modelVersionId")
        if not isinstance(version_id, int) or isinstance(version_id, bool):
            version_id = None
        version = (versions or {}).get(version_id, {})
        if not isinstance(version, dict):
            version = {}
        model = version.get("model")
        if not isinstance(model, dict):
            model = {}
        kind = str(resource.get("type") or model.get("type") or "resource").lower()
        name = _scalar(resource.get("name")) or _scalar(model.get("name"))
        version_name = _scalar(version.get("name")) or _scalar(resource.get("versionName"))
        if name and version_name:
            name += f" · {version_name}"
        if not name:
            name = f"Версия Civitai #{version_id}" if version_id else _scalar(resource.get("hash"))
        if not name:
            continue
        identity = (kind, name.casefold())
        if identity in seen:
            continue
        seen.add(identity)
        weight = _scalar(resource.get("weight"))
        if kind in ("checkpoint", "model"):
            result.model = name
        elif kind in ("lora", "locon"):
            loras.append(f"<lora:{name}:{weight}>" if weight else name)
        else:
            target = "upscaler" if kind == "upscaler" else f"resource_{kind}"
            result.metadata[target] = "\n".join(filter(None, (result.metadata.get(target), name)))
        if not resource.get("name") and not model.get("name") and version_id:
            result.warnings.append(f"Имя ресурса #{version_id} недоступно; сохранён его номер.")
    if resources:
        # Исходные идентификаторы позволяют восстановить ссылки и типы ресурсов.
        result.metadata["_civitai_resources"] = json.dumps(resources, ensure_ascii=False)
    if not loras:
        loras = re.findall(r"<lora:[^<>]+>", result.positive, flags=re.IGNORECASE)
    result.lora = "\n".join(loras)
    if nested:
        result.warnings.append("Не перенесены сложные блоки: " + ", ".join(nested) + ".")
    if not meaningful and not resources:
        raise ValueError("Не найдены промт, ресурсы или параметры генерации.")
    if not result.positive:
        result.warnings.append("Positive отсутствует в источнике; поле оставлено пустым.")
    if not resources:
        result.warnings.append(
            "Источник не передал список Resources used. Конкретный checkpoint, LoRA и их веса "
            "можно перенести помощником для браузера или заполнить вручную."
        )
    if not set(result.metadata) - {"source_url"}:
        result.warnings.append(
            "Параметры генерации отсутствуют; перенесены только доступные тексты промтов."
        )
    write_metadata(result.metadata)
    return result
