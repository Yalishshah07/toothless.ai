@echo off
set "SRC=%~dp0vscode-extension"
set "DST=%USERPROFILE%\.vscode\extensions\toothless-local.toothless-study-0.1.0"
if not exist "%USERPROFILE%\.vscode\extensions" mkdir "%USERPROFILE%\.vscode\extensions"
if exist "%DST%" rmdir /s /q "%DST%"
xcopy /E /I /Y "%SRC%" "%DST%" >nul
echo Installed Toothless VS Code extension to:
echo   %DST%
echo.
echo Now reload VS Code (Ctrl+Shift+P -^> "Developer: Reload Window")!
pause
