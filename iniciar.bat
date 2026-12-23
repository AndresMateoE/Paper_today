@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================
echo   Paper Today · RMN
echo ==============================================
echo.

call :find_uv
if not defined UV_FOUND (
    echo [!] No se encontro "uv" en esta computadora.
    echo     Paper Today usa uv para instalar Python 3.11 y sus librerias
    echo     de forma automatica y sin modificar tu sistema.
    echo.
    choice /C SN /M "Queres instalar uv ahora automaticamente?"
    if errorlevel 2 (
        echo.
        echo Podes instalarlo manualmente abriendo PowerShell y ejecutando:
        echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        echo.
        echo Mas info: https://docs.astral.sh/uv/getting-started/installation/
        echo.
        pause
        exit /b 1
    )

    echo.
    echo Instalando uv, por favor espera...
    powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    if errorlevel 1 (
        echo.
        echo [ERROR] No se pudo instalar uv automaticamente.
        echo Proba instalarlo manualmente desde PowerShell:
        echo   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        echo.
        pause
        exit /b 1
    )

    call :find_uv
    if not defined UV_FOUND (
        echo.
        echo [!] uv se instalo, pero todavia no aparece en esta ventana.
        echo     Cerrala y volve a abrir iniciar.bat.
        echo.
        pause
        exit /b 1
    )
    echo [OK] uv instalado correctamente.
    echo.
)

if not exist ".env" (
    echo [Nota] No se encontro el archivo .env.
    echo        La app funciona igual, pero para evitar limites diarios de OpenAlex
    echo        conviene copiar .env.example a .env y pegar tu API key gratuita.
    echo        Instrucciones en README.md.
    echo.
)

echo Iniciando Paper Today en tu navegador...
uv run python scripts/run_app.py
if errorlevel 1 (
    echo.
    echo [ERROR] La aplicacion se cerro con un error.
)
pause
exit /b 0

:find_uv
set "UV_FOUND="
where uv >nul 2>&1
if not errorlevel 1 (
    set "UV_FOUND=1"
    exit /b 0
)
if exist "%USERPROFILE%\.local\bin\uv.exe" (
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
    set "UV_FOUND=1"
    exit /b 0
)
if exist "%LOCALAPPDATA%\uv\bin\uv.exe" (
    set "PATH=%LOCALAPPDATA%\uv\bin;%PATH%"
    set "UV_FOUND=1"
    exit /b 0
)
exit /b 0
