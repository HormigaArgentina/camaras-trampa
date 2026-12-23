@echo off
cd /d "%~dp0"
echo Creando entorno de Python...
python -m venv venv || (echo No se encontro Python. Instalalo desde python.org & pause & exit /b 1)
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Instalacion terminada. Para abrir la app: doble clic en iniciar.bat
pause
