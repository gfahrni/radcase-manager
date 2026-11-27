@echo off
setlocal
cd /d "%~dp0"

if not exist "python\python.exe" (
  echo.
  echo Python embarque introuvable dans le dossier "python".
  echo L'archive est peut-etre incomplete : retelechargez-la et extrayez tout le dossier.
  echo.
  pause
  exit /b 1
)

echo Demarrage de RadCase...
echo.
"python\python.exe" app.py %*
echo.
echo Serveur arrete. Appuyez sur une touche pour fermer cette fenetre.
pause >nul
