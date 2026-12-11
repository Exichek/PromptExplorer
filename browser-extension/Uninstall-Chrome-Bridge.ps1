$ErrorActionPreference = 'Stop'
$registryKey = 'HKCU:\Software\Google\Chrome\NativeMessagingHosts\com.exichek.promptexplorer'
if (Test-Path -LiteralPath $registryKey) { Remove-Item -LiteralPath $registryKey }
Write-Output 'Регистрация связи с Chrome удалена. Расширение можно удалить через chrome://extensions. Библиотека и очередь импорта сохранены.'
