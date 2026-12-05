@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Muhasebe Calisma Alani
echo.
echo  Muhasebe Calisma Alani
echo  ----------------------
echo  [1] Ornek verilerle ac
echo  [2] Kendi calisma alanimi ac
echo  [3] Juri demosunu ac
echo.
set "DESK_PORT=8770"
choice /c 123 /n /m "Seciminiz [1/2/3]: "
if errorlevel 255 goto error
if errorlevel 3 goto jury
if errorlevel 2 goto live
set "DESK_DB=data\ornek-calisma.sqlite3"
set "DESK_MODE=demo"
goto setup

:live
set "DESK_DB=data\pilot.sqlite3"
set "DESK_MODE=live"
goto setup

:jury
set "DESK_DB=data\juri-demo.sqlite3"
set "DESK_MODE=demo"
set "DESK_PORT=8774"

:setup
set "DESK_PY=.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" goto dependencies
py -3 -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if errorlevel 1 goto alternate
py -3 -m venv .venv
if errorlevel 1 goto error
goto dependencies

:alternate
python -c "import sys; sys.exit(sys.version_info < (3,11))" >nul 2>&1
if errorlevel 1 goto python_missing
python -m venv .venv
if errorlevel 1 goto error

:dependencies
"%DESK_PY%" -c "import openpyxl, xlsxwriter, pypdfium2, PIL" >nul 2>&1
if not errorlevel 1 goto seed
echo Ilk kurulum: Python bagimliliklari yukleniyor.
"%DESK_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto error

:seed
if /i not "%DESK_MODE%"=="demo" goto launch
if exist "%DESK_DB%" goto launch
"%DESK_PY%" -B seed_demo.py --db "%DESK_DB%"
if errorlevel 1 goto error

:launch
"%DESK_PY%" -B app.py --db "%DESK_DB%" --port %DESK_PORT% --open
if errorlevel 1 goto error
exit /b 0

:python_missing
echo.
echo  [HATA] Python 3.11 veya daha yeni bir surum bulunamadi (veya .venv olusturulamadi).
echo  1. https://www.python.org/downloads/ adresinden Python 3.11+ indirin.
echo  2. Kurulumda "Add python.exe to PATH" secenegini isaretleyin.
echo  3. Bu dosyayi (Baslat.cmd) yeniden calistirin; sanal ortam (.venv) otomatik kurulur.
echo.
pause
exit /b 1

:error
echo Uygulama baslatilamadi. Yukaridaki hata mesajini kontrol edin.
pause
exit /b 1
