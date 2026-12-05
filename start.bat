@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title IG 投稿自動化工作流

set "PY="
if exist "%~dp0.python\python.exe" set "PY=%~dp0.python\python.exe"
if not defined PY if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY (py -3 --version >nul 2>nul && set "PY=py -3")
if not defined PY (python --version >nul 2>nul && set "PY=python")
if not defined PY if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" set "PY=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"

if not defined PY (
  echo.
  echo [X] 找不到 Python,無法啟動。
  echo     請到 https://www.python.org/downloads/ 安裝 Python 3.11 或以上,
  echo     安裝時務必勾選 "Add python.exe to PATH",然後再執行本檔案。
  echo.
  pause
  exit /b 1
)

%PY% -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo 首次啟動,正在安裝 Pillow 圖片處理套件...
  %PY% -m pip install --disable-pip-version-check --quiet Pillow
)

echo 使用 Python:%PY%
echo 啟動中,瀏覽器會自動開啟審核台...
echo.
%PY% -m app run %*
echo.
echo 流程已停止。
pause
