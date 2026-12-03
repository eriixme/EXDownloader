@echo off
REM ============================================================
REM EX DOWNLOADER - build a single Windows exe
REM Requires: Python 3.9+ installed and on PATH
REM Output:   dist\EXDownloader.exe
REM ============================================================
cd /d "%~dp0"

echo [1/2] Installing dependencies...
python -m pip install -r requirements.txt pyinstaller || goto :error

echo [2/2] Building exe...
python -m PyInstaller --noconfirm --onefile --windowed --name EXDownloader ^
  --icon icon.ico ^
  --add-data "index.html;." ^
  --add-data "icon.ico;." ^
  --collect-all webview ^
  app.py || goto :error

echo.
echo Done! Your exe is at: dist\EXDownloader.exe
echo NOTE: ffmpeg must be installed on the PC that runs it.
pause
goto :eof

:error
echo.
echo Build FAILED - see the messages above.
pause
