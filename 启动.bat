@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem ---- 找 Python：先看 python_path.txt，再试 PATH 和常见安装位置 ----
set "PY="
if exist "%~dp0python_path.txt" (
    for /f "usebackq delims=" %%L in ("%~dp0python_path.txt") do (
        if not defined PY if exist "%%~L" set "PY=%%~L"
    )
)
if not defined PY (
    python -c "import sys" >nul 2>nul && set "PY=python"
)
if not defined PY (
    py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
    for %%D in (
        "%LOCALAPPDATA%\Programs\Python\Python313"
        "%LOCALAPPDATA%\Programs\Python\Python312"
        "%LOCALAPPDATA%\Programs\Python\Python311"
        "%LOCALAPPDATA%\Programs\Python\Python310"
        "C:\Python313" "C:\Python312" "C:\Python311" "C:\Python310"
    ) do (
        if not defined PY if exist "%%~D\python.exe" set "PY=%%~D\python.exe"
    )
)
if not defined PY goto :nopy

if not exist "%~dp0libs" goto :nodeps
if not exist "%~dp0models" goto :nomodel

rem 有 pythonw.exe 就用它，避免弹黑框
set "PYW=%PY%"
for %%F in ("%PY%") do (
    if exist "%%~dpFpythonw.exe" set "PYW=%%~dpFpythonw.exe"
)
start "" "%PYW%" "%~dp0app.py"
exit /b

:nopy
echo.
echo 没有找到 Python。请先安装 Python 3.10 或更高版本，安装时勾选 "Add Python to PATH"。
echo 下载地址：https://www.python.org/downloads/
echo 也可以把 python.exe 的完整路径写进本目录的 python_path.txt。
echo.
pause
exit /b 1

:nodeps
echo.
echo 还没安装运行库。请先双击运行「安装依赖.bat」。
echo.
pause
exit /b 1

:nomodel
echo.
echo 还没下载语音识别模型。请先双击运行「安装依赖.bat」，或执行：
echo     python tools\download_model.py
echo.
pause
exit /b 1
