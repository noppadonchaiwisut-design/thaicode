@echo off
setlocal
for %%I in ("%~dp0..") do set "THAICODE_ROOT=%%~fI"
if defined PYTHONPATH (
    set "PYTHONPATH=%THAICODE_ROOT%\src;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%THAICODE_ROOT%\src"
)
python -X utf8 -m thaicode %*
set "THAICODE_EXIT=%ERRORLEVEL%"
endlocal & exit /b %THAICODE_EXIT%
