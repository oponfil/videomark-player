@echo off
rem Drop a folder with videos on this file, or double-click it and choose the folder.
rem Keep this window open while you watch.
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
set "DIR=%~1"
if not defined DIR for /f "usebackq delims=" %%d in (`powershell -NoProfile -STA -Command "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; $d=New-Object Windows.Forms.FolderBrowserDialog; $d.Description='Folder with videos to review'; if($d.ShowDialog() -eq 'OK'){$d.SelectedPath}"`) do set "DIR=%%d"
if not defined DIR exit /b 1
start "" /b powershell -NoProfile -Command "Start-Sleep 2; Start-Process 'http://127.0.0.1:8765/'"
python "%~dp0server.py" "%DIR%"
pause
