/* Скопировать данные открытой картинки, доступные текущему посетителю Civitai. */
(() => {
  "use strict";
  const hosts = new Set(["civitai.com", "www.civitai.com", "civitai.red", "www.civitai.red"]);

  function normalize(data, id) {
    if (!data || typeof data !== "object" || (!data.meta && !Array.isArray(data.resources))) {
      throw new Error("Civitai вернул неизвестный формат. Данные не скопированы.");
    }
    const meta = { ...(data.meta || {}) };
    const resources = (Array.isArray(data.resources) ? data.resources : []).map(resource => {
      const item = {
        type: String(resource.modelType || resource.type || "resource").toLowerCase(),
        name: resource.modelName || resource.name || "",
        versionName: resource.versionName || "",
      };
      const version = resource.modelVersionId ?? resource.versionId;
      if (Number.isSafeInteger(version) && version > 0) item.modelVersionId = version;
      const weight = resource.strength ?? resource.weight;
      if (weight !== null && weight !== undefined) item.weight = weight;
      return item;
    });
    if (resources.length) {
      meta.civitaiResources = resources;
      delete meta.resources;
    }
    if (!meta.prompt && !meta.negativePrompt && !resources.length) {
      throw new Error("На этой странице нет доступных промтов или ресурсов. Войдите в Civitai и раскройте Generation data.");
    }
    return { id, type: "image", meta };
  }

  async function load(env) {
    const match = /^\/images\/([1-9]\d*)\/?$/.exec(env.location.pathname);
    if (env.location.protocol !== "https:" || !hosts.has(env.location.hostname) || !match) {
      throw new Error("Откройте страницу конкретного арта на Civitai, затем нажмите закладку «В PromptExplorer».");
    }
    const id = Number(match[1]);
    if (!Number.isSafeInteger(id)) throw new Error("Некорректный номер картинки.");
    const input = encodeURIComponent(JSON.stringify({ json: { id } }));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15000);
    let response, body;
    try {
      response = await env.fetch("/api/trpc/image.getGenerationData?input=" + input, {
        credentials: "same-origin", redirect: "error", signal: controller.signal,
      });
      if (!response.ok) throw new Error("Civitai не отдал данные (HTTP " + response.status + "). Проверьте вход в аккаунт и доступность Generation data.");
      const length = Number(response.headers.get("content-length"));
      if (length > 2 * 1024 * 1024) throw new Error("Ответ Civitai больше 2 МБ.");
      body = await response.text();
      if (new TextEncoder().encode(body).length > 2 * 1024 * 1024) throw new Error("Ответ Civitai больше 2 МБ.");
    } finally {
      clearTimeout(timer);
    }
    const payload = JSON.parse(body);
    const entry = Array.isArray(payload) ? payload[0] : payload;
    if (entry?.error) throw new Error("Civitai ограничил доступ к данным. Откройте доступный арт в своём аккаунте.");
    const envelope = entry?.result?.data;
    const record = normalize(envelope?.json ?? envelope, id);
    record.source_url = env.location.origin + "/images/" + id;
    // URL берём из записи текущего изображения, не из миниатюр соседних артов.
    try {
      const detailResponse = await env.fetch("/api/trpc/image.get?input=" + input, {
        credentials: "same-origin", redirect: "error", signal: AbortSignal.timeout(15000),
      });
      if (detailResponse.ok) {
        const detailPayload = await detailResponse.json();
        const detailEntry = Array.isArray(detailPayload) ? detailPayload[0] : detailPayload;
        const detailEnvelope = detailEntry?.result?.data;
        const detail = detailEnvelope?.json ?? detailEnvelope;
        if (String(detail?.id) === String(id) && typeof detail.url === "string") {
          const rawUrl = /^[a-f0-9-]{36}$/i.test(detail.url)
            ? "https://image.civitai.com/xG1nkqKTMzGDvpLrqFT7WA/" + detail.url + "/width=512/" + id + ".jpeg"
            : detail.url;
          const image = new URL(rawUrl);
          if (image.protocol === "https:" && ["image.civitai.com", "image.civitai.red"].includes(image.hostname)) record.url = image.href;
        }
      }
    } catch { /* Метаданные сохраняются и при недоступности превью. */ }
    return record;
  }

  function saveJson(record, env) {
    // Файл создаётся только по нажатию пользователя, без отправки данных на сервер.
    const blob = new env.Blob([JSON.stringify(record, null, 2)], {type: "application/json;charset=utf-8"});
    const url = env.URL.createObjectURL(blob);
    const link = env.document.createElement("a");
    link.href = url;
    link.download = "Civitai-" + record.id + ".json";
    link.click();
    env.setTimeout(() => env.URL.revokeObjectURL(url), 1000);
  }

  function present(record, env) {
    const doc = env.document;
    doc.getElementById("promptexplorer-export")?.remove();
    const host = doc.createElement("div");
    host.id = "promptexplorer-export";
    host.style.cssText = "position:fixed;inset:0;z-index:2147483647;background:#0009;display:grid;place-items:center";
    const root = host.attachShadow({ mode: "open" });
    root.innerHTML = '<style>:host{font:15px system-ui;color:#eee}.box{background:#242730;border:1px solid #48505e;border-radius:16px;padding:24px;width:min(640px,85vw)}h2{margin-top:0}textarea{box-sizing:border-box;width:100%;height:220px;background:#17191f;color:#eee;border:1px solid #48505e;padding:12px;border-radius:8px}button{padding:10px 18px;margin:12px 8px 0 0;background:#315b85;color:white;border:0;border-radius:8px;cursor:pointer}</style><div class="box"><h2>В PromptExplorer</h2><p></p><textarea readonly aria-label="Метаданные для импорта"></textarea><div><button id="copy">Скопировать</button><button id="save">Сохранить JSON</button><button id="close">Закрыть</button></div><p id="status"></p></div>';
    const resources = record.meta.civitaiResources || record.meta.resources || [];
    root.querySelector("p").textContent = "Получено ресурсов: " + resources.length + ". В приложении: Импорт с Civitai → Copy All / JSON → Вставить из буфера обмена.";
    const text = JSON.stringify(record, null, 2);
    const area = root.querySelector("textarea");
    area.value = text;
    root.getElementById("save").onclick = () => saveJson(record, env);
    root.getElementById("close").onclick = () => host.remove();
    const copy = async () => {
      try {
        await env.navigator.clipboard.writeText(text);
        root.getElementById("status").textContent = "Скопировано. Теперь вставьте данные в PromptExplorer.";
      } catch {
        area.focus(); area.select();
        root.getElementById("status").textContent = "Браузер запретил копирование. Нажмите Ctrl+C: JSON уже выделен.";
      }
    };
    root.getElementById("copy").onclick = copy;
    doc.body.append(host);
    void copy();
  }

  if (typeof window === "undefined" && typeof module !== "undefined") {
    module.exports = { normalize, load, saveJson };
    return;
  }
  if (window.__PROMPTEXPLORER_NATIVE__) {
    window.__PROMPTEXPLORER_EXPORT__ = { load, normalize };
    return;
  }
  void load(window).then(record => present(record, window)).catch(error => {
    window.alert("PromptExplorer: " + (error.name === "AbortError" ? "Civitai не ответил за 15 секунд." : error.message));
  });
})();
