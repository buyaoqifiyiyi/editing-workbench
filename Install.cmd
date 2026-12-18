@echo off
setlocal
set "skillOption="
if not exist "%USERPROFILE%\.agents\skills\editing-workbench" set "skillOption=-SyncSkill"
set "modeOption=-PluginOnly"
if not "%~1"=="" set "modeOption="
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %modeOption% -InstallCopy -InstallPlugin %skillOption% %*
set "result=%errorlevel%"
if "%result%"=="0" (
    echo OpenEdit setup completed.
) else (
    echo OpenEdit setup failed. See the message above.
)
if "%~1"=="" pause
exit /b %result%
