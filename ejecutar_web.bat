@echo off
cd /d "%~dp0"
echo Instalando/verificando dependencias...
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo No se pudieron instalar las dependencias. Verifica que Python y pip funcionen correctamente.
    pause
    exit /b 1
)
echo.
echo Iniciando L5L Elo Web...
python run.py
pause
