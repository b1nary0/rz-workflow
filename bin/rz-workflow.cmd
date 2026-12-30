@echo off
rem bin/rz-workflow for PowerShell and cmd. "python3" can be the Microsoft Store stub, which fails.
setlocal
for %%P in (python3 python py) do (
    %%P -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "found=%%P" && goto run
)
echo rz-workflow needs Python 3.10 or later on PATH. 1>&2
exit /b 1
:run
%found% "%~dp0..\scripts\workflow.py" %*
exit /b %errorlevel%
