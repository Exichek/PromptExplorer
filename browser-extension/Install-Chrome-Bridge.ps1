param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$hostName = 'com.exichek.promptexplorer'
$expectedId = 'kkbhkeceanmfplhmadblkalcfgikcioh'
$extensionManifest = Join-Path $PSScriptRoot 'chrome\manifest.json'
$hostExecutable = Join-Path $PSScriptRoot 'PromptExplorerBrowserHost\PromptExplorerBrowserHost.exe'
if (-not (Test-Path -LiteralPath $hostExecutable -PathType Leaf)) { throw 'Не найден компонент связи. Распакуйте весь архив.' }
$extension = Get-Content -LiteralPath $extensionManifest -Raw -Encoding UTF8 | ConvertFrom-Json
$digest = [System.Security.Cryptography.SHA256]::Create().ComputeHash([Convert]::FromBase64String($extension.key))
$actualId = -join ($digest[0..15] | ForEach-Object { [char](97 + ($_ -shr 4)); [char](97 + ($_ -band 15)) })
if ($actualId -ne $expectedId) { throw 'Идентификатор расширения отличается от ожидаемого. Установка отменена.' }
if ($CheckOnly) { Write-Output 'Файлы компонента и идентификатор расширения проверены. Реестр не менялся.'; exit 0 }
$settingsDirectory = Join-Path $env:APPDATA 'PromptExplorer'
[System.IO.Directory]::CreateDirectory($settingsDirectory) | Out-Null
$manifestPath = Join-Path $settingsDirectory 'chrome-native-host.json'
$manifest = @{ name=$hostName; description='Передача арта в PromptExplorer'; path=[System.IO.Path]::GetFullPath($hostExecutable); type='stdio'; allowed_origins=@("chrome-extension://$expectedId/") }
[System.IO.File]::WriteAllText($manifestPath, ($manifest | ConvertTo-Json -Depth 4), [System.Text.UTF8Encoding]::new($false))
$registryKey = "HKCU:\Software\Google\Chrome\NativeMessagingHosts\$hostName"
New-Item -Path $registryKey -Force | Out-Null
Set-Item -LiteralPath $registryKey -Value $manifestPath
New-ItemProperty -LiteralPath $registryKey -Name DataDirectory -Value $settingsDirectory -PropertyType String -Force | Out-Null
Write-Output 'Связь с Chrome установлена для текущего пользователя. Права администратора не нужны.'
Write-Output 'Теперь загрузите папку chrome на странице chrome://extensions и откройте PromptExplorer.'
Write-Output 'Если переместите эту папку, повторно запустите установку связи.'
