@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 建立 Python 環境

set "PY="
if exist "%~dp0.python\python.exe" set "PY=%~dp0.python\python.exe"
if not defined PY (py -3 --version >nul 2>nul && set "PY=py -3")
if not defined PY (python --version >nul 2>nul && set "PY=python")

if not defined PY (
  echo [X] 找不到 Python。請先安裝:https://www.python.org/downloads/
  pause
  exit /b 1
)

echo 建立獨立環境 .venv ...
%PY% -m venv .venv
if errorlevel 1 (
  echo [X] 建立 .venv 失敗。
  pause
  exit /b 1
)

echo 安裝 Pillow ...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install --quiet Pillow

echo.
echo 完成!之後直接執行 start.bat 即可。
echo 若要改用個人帳號的非官方發文方式,請再執行:
echo     .venv\Scripts\python.exe -m pip install instagrapi
pause
