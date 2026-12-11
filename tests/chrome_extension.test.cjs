/* Проверки расширения без браузера, сети и пользовательского аккаунта. */
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {allowed,importActive}=require('../browser-extension/chrome/worker.js');
test('Разрешена только страница конкретного арта Civitai',()=>{
  assert.ok(allowed('https://civitai.red/images/123?foo=bar'));
  for(const url of ['http://civitai.red/images/123','https://civitai.red.evil.test/images/123','https://civitai.com/models/123','file:///images/123']) assert.ok(!allowed(url));
});
function api(record={id:123,source_url:'https://civitai.red/images/123',meta:{prompt:'forest'}}){
  const calls=[];
  return {calls,tabs:{query:async()=>[{id:5,url:'https://civitai.red/images/123'}]},
    scripting:{executeScript:async options=>{calls.push(options);return options.files||calls.length<3?[]:[{result:{record}}];}},
    runtime:{sendNativeMessage:async(name,message)=>{calls.push({name,message});return {ok:true};}}};
}
test('Передаёт полный результат в установленный native host',async()=>{
  const mock=api(); assert.deepEqual(await importActive(mock),{ok:true});
  assert.equal(mock.calls[0].world,'MAIN');
  assert.deepEqual(mock.calls[1].files,['export-runtime.js']);
  assert.equal(mock.calls[3].name,'com.exichek.promptexplorer');
  assert.equal(mock.calls[3].message.record.id,123);
});
test('Не запрашивает сайт и host на другой вкладке',async()=>{
  const mock=api();mock.tabs.query=async()=>[{id:5,url:'https://example.com'}];
  await assert.rejects(importActive(mock));assert.equal(mock.calls.length,0);
});
test('Не передаёт другой арт при смене страницы',async()=>{
  const mock=api({id:124,source_url:'https://civitai.red/images/124',meta:{prompt:'forest'}});
  await assert.rejects(importActive(mock),/изменилась/);assert.equal(mock.calls.length,3);
});
test('Даёт понятную инструкцию при отсутствии компонента связи',async()=>{
  const mock=api();mock.runtime.sendNativeMessage=async()=>{throw new Error('Specified native messaging host not found.');};
  await assert.rejects(importActive(mock),/Install-Chrome-Bridge.cmd/);
});
