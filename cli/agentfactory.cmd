@echo off
rem Thin Windows launcher for the Agents Factory CLI.
rem Prefers the py launcher (Python 3), falls back to python on PATH.
setlocal
where py >NUL 2>NUL
if errorlevel 1 goto :nopy
py -3 "%~dp0agentfactory.py" %*
exit /b %ERRORLEVEL%
:nopy
python "%~dp0agentfactory.py" %*
exit /b %ERRORLEVEL%
