@echo off
rem Double-click this file to use chatlift without typing commands.
rem It installs chatlift in its own folder and does not change your other programs.
setlocal
title chatlift
set "HOME_DIR=%LOCALAPPDATA%\chatlift"
set "FILES=%USERPROFILE%\chatlift"
if not defined CHATLIFT_SOURCE set "CHATLIFT_SOURCE=chatlift"
set "RUN=%HOME_DIR%\Scripts\python.exe"

if exist "%RUN%" goto update

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY goto nopython

echo Setting up chatlift. This happens only the first time ...
%PY% -m venv "%HOME_DIR%"
if errorlevel 1 goto failed

:update
"%RUN%" -m pip install --quiet --disable-pip-version-check --upgrade "%CHATLIFT_SOURCE%"
if errorlevel 1 (
  "%RUN%" -c "import chatlift.menu" >nul 2>nul
  if errorlevel 1 goto failed
  echo I could not look for a new version. Going on with the installed one.
)

if not exist "%FILES%" mkdir "%FILES%"
cd /d "%FILES%"
"%RUN%" -m chatlift %*
if errorlevel 1 pause
exit /b

:nopython
echo chatlift needs Python 3.10 or newer.
echo Get it from https://www.python.org/downloads/ and then start this file again.
pause
exit /b 1

:failed
echo.
echo The setup did not work. Please check your internet connection and start this file again.
pause
exit /b 1
