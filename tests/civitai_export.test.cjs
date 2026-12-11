/* Проверки помощника на нейтральных ответах без браузера, сети и аккаунта. */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { normalize, load } = require("../src/promptexplorer/resources/civitai_export.js");
const { saveJson } = require("../src/promptexplorer/resources/civitai_export.js");
test("Сохраняет JSON-файл с ресурсами и ссылкой на превью", async () => {
  let blob, clicked=false, revoked=false;
  const link={click(){clicked=true;}};
  const record={id:123,url:"https://image.civitai.com/example.png",meta:{prompt:"forest",civitaiResources:[{name:"Light",type:"lora",weight:0.4}]}};
  saveJson(record,{Blob,document:{createElement(){return link;}},URL:{createObjectURL(value){blob=value;return "blob:local";},revokeObjectURL(){revoked=true;}},setTimeout(fn){fn();}});
  assert.equal(link.download,"Civitai-123.json");
  assert.deepEqual(JSON.parse(await blob.text()),record);
  assert.ok(clicked && revoked);
});
const data = {
  meta: { prompt: "forest", negativePrompt: "blur", steps: 30, seed: "9223372036854775807" },
  resources: [
    { modelType: "Checkpoint", modelName: "Forest", versionName: "v1", modelVersionId: 10 },
    { modelType: "LORA", modelName: "Light", versionName: "v2", modelVersionId: 20, strength: 0.35 },
    { modelType: "LORA", modelName: "Detail", versionName: "v1", modelVersionId: 21, strength: 0 },
  ],
};
test("Свёрнутый список страницы не ограничивает ресурсы и превью берётся по ID", async () => {
  const all = { ...data, resources: [...data.resources, {modelType:"LORA", modelName:"Hidden one", strength:0.6}, {modelType:"LORA", modelName:"Hidden two", strength:0.8}] };
  const env = {location:{protocol:"https:",hostname:"civitai.com",pathname:"/images/123",origin:"https://civitai.com"}, document: {querySelector(){throw new Error("Не читать видимые строки");}},
    fetch: async url => ({ok:true,headers:new Headers(),text:async()=>JSON.stringify({result:{data:{json:all}}}),json:async()=>({result:{data:{json:{id:123,url:"https://image.civitai.com/example.png"}}}})})};
  const record=await load(env);
  assert.equal(record.meta.civitaiResources.length,5);
  assert.equal(record.meta.civitaiResources[4].weight,0.8);
  assert.equal(record.url,"https://image.civitai.com/example.png");
});
test("Переносит отдельный список ресурсов и нулевой вес", () => {
  const result = normalize(data, 123);
  assert.equal(result.meta.civitaiResources[0].name, "Forest");
  assert.equal(result.meta.civitaiResources[1].weight, 0.35);
  assert.equal(result.meta.civitaiResources[2].weight, 0);
  assert.equal(result.meta.seed, "9223372036854775807");
  assert.equal(data.meta.civitaiResources, undefined);
});
test("Преобразует UUID текущего арта в URL миниатюры", async () => {
  const env = {location:{protocol:"https:",hostname:"civitai.com",pathname:"/images/123",origin:"https://civitai.com"}, fetch:async()=>({ok:true,headers:new Headers(),text:async()=>JSON.stringify({result:{data:{json:data}}}),json:async()=>({result:{data:{json:{id:123,url:"11111111-2222-4333-8444-555555555555"}}}})})};
  const record=await load(env);
  assert.match(record.url,/\/11111111-2222-4333-8444-555555555555\/width=512\/123.jpeg$/);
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
