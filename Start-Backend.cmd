@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title SpeakUp AI - backend (Django)

rem 1) Python 3.10+ ni topish: py launcher, PATH, keyin %LOCALAPPDATA%\Programs\Python
set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
  for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
    "%%D\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY="%%D\python.exe""
  )
)
if not defined PY (
  echo Python 3.10+ topilmadi. https://www.python.org/downloads/ dan Python o'rnating
  echo ^(o'rnatishda "Add python.exe to PATH" belgisini qo'ying^), keyin bu faylni qayta ishga tushiring.
  pause
  exit /b 1
)
echo Python: & %PY% --version

rem 2) Virtual muhit (.venv) va paketlar
if not exist ".venv\Scripts\python.exe" (
  echo Virtual muhit yaratilmoqda...
  %PY% -m venv .venv
  if errorlevel 1 ( pause & exit /b 1 )
)
set "VPY=.venv\Scripts\python.exe"
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if errorlevel 1 (
  echo Paketlar o'rnatilmoqda ^(birinchi marta 1-2 daqiqa^)...
  "%VPY%" -m pip install --disable-pip-version-check -q --upgrade pip
  "%VPY%" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 ( echo Paketlarni o'rnatib bo'lmadi. Internetni tekshiring. & pause & exit /b 1 )
  copy /y requirements.txt ".venv\requirements.installed" >nul
)

rem 3) Sozlamalar; keyin "dev" buyrug'i: migrate + demo ma'lumotlar + tozalash + server
if not exist .env copy .env.example .env >nul
echo.
echo Backend: http://127.0.0.1:8010/   API: /api/v1/   Admin: /admin/
echo Bu oynani yopmang. To'xtatish: Ctrl+C
"%VPY%" manage.py dev 127.0.0.1:8010
pause
