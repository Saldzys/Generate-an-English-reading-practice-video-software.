@echo off
chcp 65001 >nul
cd /d "%~dp0"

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

echo.
echo [1/2] 安装运行库到 libs 文件夹（约 80MB，用清华镜像）...
call %PY% -m pip install --upgrade -r requirements.txt --target libs -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 (
    echo.
    echo 安装失败。可以换官方源重试：
    echo   python -m pip install -r requirements.txt --target libs
    echo.
    pause
    exit /b 1
)

echo.
echo [2/2] 下载语音识别模型（约 145MB，只有「导入音频」功能需要）...
call %PY% tools\download_model.py base

echo.
echo 全部完成。以后双击「启动.bat」即可使用。
pause
exit /b

:nopy
echo.
echo 没有找到 Python。请先安装 Python 3.10 或更高版本，安装时勾选 "Add Python to PATH"。
echo 下载地址：https://www.python.org/downloads/
echo.
pause
exit /b 1
