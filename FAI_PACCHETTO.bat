@echo off
chcp 65001 >nul
title SCN - pacchetto
cd /d "%~dp0"
echo  Preparo lo zip di SCN da dare agli altri (qualche minuto)...
echo.
"python\python.exe" crea_pacchetto.py
echo.
echo  Lo zip e' nella cartella _pacchetto. Puoi chiudere questa finestra.
pause >nul
