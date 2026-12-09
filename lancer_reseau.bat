@echo off
echo ====================================================
echo   Lancement de Biblioonline en Mode Reseau Local
echo ====================================================
echo.

:: 1. Activer l'environnement virtuel (.venv)
call .venv\Scripts\activate.bat

:: 2. Recuperer et afficher l'adresse IP locale
echo Recherche de ton adresse IP locale...
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /c:"IPv4"') do (
    set IP=%%a
)
:: Nettoyer les espaces
set IP=%IP:~1%

echo.
echo ====================================================
echo ACCES DEPUIS TON TELEPHONE / SECOND PC :
echo http://%IP%:8000
echo ====================================================
echo.

:: 3. Lancer le serveur Django sur le port 8000
python manage.py runserver 0.0.0.0:8000
pause
