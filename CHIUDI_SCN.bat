@echo off
rem Chiude tutte le copie di SCN avviate da questa cartella (programma, aiutanti, ponte dello scanner). Non tocca altro.
echo Closing SCN... / Chiudo SCN...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=(Resolve-Path '%~dp0').Path; $p=Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($d, [StringComparison]::OrdinalIgnoreCase) }; if($p){ $p | ForEach-Object { Write-Host ('  closed / chiuso ' + $_.Name + ' ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } } else { Write-Host '  SCN was not open / SCN non era aperto' }; Remove-Item -LiteralPath (Join-Path $d '.ponte_stop') -ErrorAction SilentlyContinue"
echo Done. Now switch the scanner off and on, then open SCN again.
echo Fatto. Ora spegni e riaccendi lo scanner, poi riapri SCN.
timeout /t 6 >nul
