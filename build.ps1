# 一键打包 ngrok 快速配置与映射工具为单文件 exe
# 用法:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

python -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name ngrok-ui `
  --icon icons/app.ico `
  --add-data "icons/app.ico;icons" `
  --add-data "icons/app.png;icons" `
  --add-data "ngrok.exe;." `
  app.py

Write-Host ""
Write-Host "构建完成: dist\ngrok-ui.exe"
