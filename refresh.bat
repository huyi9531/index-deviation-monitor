@echo off
chcp 65001 >nul
set PY=D:\software\Python\Python312\python.exe
cd /d "%~dp0"

echo [1/3] 抓取数据...
"%PY%" src\fetch.py
if errorlevel 1 (
  echo.
  echo 抓数有失败项。如果本地数据还能用，可以继续；否则检查代理（Clash 7897）是否开着。
  choice /c YN /m "继续生成看板?"
  if errorlevel 2 goto :end
)

echo.
echo [2/3] 重跑回测...
"%PY%" src\backtest.py
if errorlevel 1 (
  echo 回测失败，停止。
  goto :end
)

echo.
echo [3/3] 生成看板...
"%PY%" src\build.py

echo.
echo 打开 dashboard.html
start "" "dashboard.html"

:end
pause
