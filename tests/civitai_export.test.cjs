/* Проверки помощника на нейтральных ответах без браузера, сети и аккаунта. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { normalize, load } = require("../src/promptexplorer/resources/civitai_export.js");
const data = {
  meta: { prompt: "forest", negativePrompt: "blur", steps: 30, seed: "9223372036854775807" },
  resources: [
    { modelType: "Checkpoint", modelName: "Forest", versionName: "v1", modelVersionId: 10 },
    { modelType: "LORA", modelName: "Light", versionName: "v2", modelVersionId: 20, strength: 0.35 },
    { modelType: "LORA", modelName: "Detail", versionName: "v1", modelVersionId: 21, strength: 0 },
  ],
};
test("Переносит отдельный список ресурсов и нулевой вес", () => {
  const result = normalize(data, 123);
  assert.equal(result.meta.civitaiResources[0].name, "Forest");
  assert.equal(result.meta.civitaiResources[1].weight, 0.35);
  assert.equal(result.meta.civitaiResources[2].weight, 0);
  assert.equal(result.meta.seed, "9223372036854775807");
  assert.equal(data.meta.civitaiResources, undefined);
});
test("Запрашивает только текущую картинку у того же сайта", async () => {
  let request;
  const env = {
    location: { protocol: "https:", hostname: "civitai.red", pathname: "/images/123", origin: "https://civitai.red" },
    fetch: async (url, options) => {
      request = { url, options };
      return { ok: true, headers: new Headers(), text: async () => JSON.stringify({ result: { data: { json: data } } }) };
    },
  };
  const result = await load(env);
  const url = new URL(request.url, env.location.origin);
  assert.equal(url.origin, env.location.origin);
  assert.deepEqual(JSON.parse(url.searchParams.get("input")), { json: { id: 123 } });
  assert.equal(request.options.credentials, "same-origin");
  assert.equal(request.options.redirect, "error");
  assert.equal(result.source_url, "https://civitai.red/images/123");
  assert.equal(result.meta.civitaiResources.length, 3);
});
test("Не делает запрос на чужом сайте или странице модели", async () => {
  for (const [hostname, pathname] of [["example.com", "/images/123"], ["civitai.com", "/models/123"]]) {
    await assert.rejects(load({ location: { protocol: "https:", hostname, pathname }, fetch() { assert.fail("Лишний запрос"); } }));
  }
});
test("Не подменяет отказ доступа пустым успешным экспортом", async () => {
  const env = { location: { protocol: "https:", hostname: "civitai.com", pathname: "/images/123" },
    fetch: async () => ({ ok: false, status: 403 }) };
  await assert.rejects(load(env), /403/);
  assert.throws(() => normalize({ meta: {} }, 123));
});
test("Сообщает об ошибке tRPC и принимает обычный ответ без оболочки json", async () => {
  const env = { location: { protocol: "https:", hostname: "civitai.com", pathname: "/images/123", origin: "https://civitai.com" } };
  env.fetch = async () => ({ ok: true, headers: new Headers(), text: async () => '{"error":{"message":"Unauthorized"}}' });
  await assert.rejects(load(env), /ограничил доступ/);
  env.fetch = async () => ({ ok: true, headers: new Headers(), text: async () => JSON.stringify({ result: { data } }) });
  assert.equal((await load(env)).meta.prompt, "forest");
});
