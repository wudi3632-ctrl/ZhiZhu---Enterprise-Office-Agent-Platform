@echo off
REM 智助企业助手 - 启动脚本
REM Multi-Agent System Frontend - Startup Script

echo ========================================
echo   智助企业助手 - 多Agent协作系统
echo   Enterprise AI Assistant
echo ========================================
echo.

REM 设置颜色
color 0A

echo [1/3] 启动后端服务...
echo.
cd backend
start "后端服务" cmd /k "python main_simple.py"
cd ..
echo.

timeout /t 2 /nobreak >nul

echo [2/3] 启动前端服务...
echo.
cd frontend
start "前端服务" cmd /k "npm run dev"
cd ..
echo.

timeout /t 2 /nobreak >nul

echo [3/3] 服务启动完成！
echo.
echo ========================================
echo   后端服务: http://127.0.0.1:8001
echo   前端服务: http://localhost:3000
echo   API文档:   http://127.0.0.1:8001/docs
echo ========================================
echo.
echo 按任意键打开浏览器...
pause >nul

REM 打开浏览器
start http://localhost:3000

echo.
echo 服务已启动，按Ctrl+C停止各服务窗口
echo.
