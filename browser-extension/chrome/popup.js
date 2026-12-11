/* Отправка начинается только по нажатию пользователя. */
const button = document.getElementById("send");
const status = document.getElementById("status");
button.addEventListener("click", async () => {
  button.disabled = true;
  status.textContent = "Получаю данные арта и все ресурсы…";
  try {
    const result = await chrome.runtime.sendMessage({type:"import-active"});
    status.textContent = result?.ok ? "Передано. Откройте PromptExplorer и проверьте карточку. Если приложение закрыто, данные появятся при следующем запуске." : (result?.error || "Не удалось передать данные.");
  } catch {
    status.textContent = "Не удалось связаться с расширением. Повторите попытку.";
  } finally { button.disabled = false; }
});
