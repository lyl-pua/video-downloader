@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "video_downloader.pyw"
) else (
  start "" python "video_downloader.pyw"
)
