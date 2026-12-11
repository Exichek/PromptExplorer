/* Минимальные права: только текущая вкладка по явному нажатию, без доступа к cookies. */
const HOST = "com.exichek.promptexplorer";
function allowed(url) {
  try {
    const u = new URL(url);
    return u.protocol === "https:" && ["civitai.com","www.civitai.com","civitai.red","www.civitai.red"].includes(u.hostname) && !u.username && !u.password && !u.port && /^\/images\/[1-9]\d*\/?$/.test(u.pathname);
  } catch { return false; }
}
async function importActive(api) {
  const [tab] = await api.tabs.query({active:true,currentWindow:true});
  if (!tab?.id || !allowed(tab.url)) throw new Error("Откройте страницу конкретного арта: https://civitai.red/images/123.");
  const target = {tabId:tab.id};
  await api.scripting.executeScript({target,world:"MAIN",func:()=>{window.__PROMPTEXPLORER_NATIVE__=true;}});
  await api.scripting.executeScript({target,world:"MAIN",files:["export-runtime.js"]});
  const replies = await api.scripting.executeScript({target,world:"MAIN",func:async()=>{
    try {return {record:await window.__PROMPTEXPLORER_EXPORT__.load(window)};}
    catch(e){return {error:String(e.message)};}
  }});
  const result = replies[0]?.result;
  if (!result?.record) throw new Error(result?.error || "Civitai не отдал данные. Проверьте вход на сайте.");
  const expectedId = new URL(tab.url).pathname.split("/")[2];
  if (String(result.record.id) !== expectedId || !allowed(result.record.source_url)) throw new Error("Страница арта изменилась во время импорта. Повторите отправку.");
  if (new TextEncoder().encode(JSON.stringify(result.record)).length > 2*1024*1024) throw new Error("Данные арта превышают 2 МБ.");
  let response;
  try {response = await api.runtime.sendNativeMessage(HOST,{type:"import",record:result.record});}
  catch {throw new Error("Компонент связи с приложением не найден. Запустите Install-Chrome-Bridge.cmd из папки PromptExplorer, затем повторите попытку.");}
  if (!response?.ok) throw new Error(response?.error || "Приложение не приняло данные.");
  return {ok:true};
}
if (typeof module !== "undefined") module.exports={allowed,importActive};
else chrome.runtime.onMessage.addListener((message,sender,respond)=>{
  if (sender.id !== chrome.runtime.id || sender.tab || message?.type !== "import-active") return false;
  importActive(chrome).then(respond).catch(e=>respond({ok:false,error:String(e.message)}));
  return true;
});
