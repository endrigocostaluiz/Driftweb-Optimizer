@echo off
chcp 65001 >nul
title Limpeza do sistema - Driftweb
setlocal EnableDelayedExpansion

:: Verifica se está como administrador
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Execute este arquivo como ADMINISTRADOR.
    pause
    exit /b
)

echo ================= LIMPEZA DO SISTEMA =================
echo.

call :perguntar "Limpar cache de shaders NVIDIA (DXCache e GLCache)?"
if "!R!"=="S" (
    del /q /s /f "%LOCALAPPDATA%\NVIDIA\DXCache\*" 2>nul
    del /q /s /f "%LOCALAPPDATA%\NVIDIA\GLCache\*" 2>nul
    echo Cache NVIDIA limpo.
)

call :perguntar "Limpar Temp do Windows (C:\Windows\Temp)?"
if "!R!"=="S" (
    del /q /s /f "%SYSTEMROOT%\Temp\*" 2>nul
    for /d %%D in ("%SYSTEMROOT%\Temp\*") do rd /s /q "%%D" 2>nul
    echo Temp do Windows limpo.
)

call :perguntar "Limpar Temp do usuario (%%TEMP%%)?"
if "!R!"=="S" (
    del /q /s /f "%TEMP%\*" 2>nul
    for /d %%D in ("%TEMP%\*") do rd /s /q "%%D" 2>nul
    echo Temp do usuario limpo.
)

call :perguntar "Limpar DNS (ipconfig /flushdns)?"
if "!R!"=="S" ipconfig /flushdns

call :perguntar "Renovar IP (ipconfig /release e /renew)?"
if "!R!"=="S" (
    ipconfig /release
    ipconfig /renew
)

call :perguntar "Resetar Winsock (requer reiniciar o PC)?"
if "!R!"=="S" netsh winsock reset

call :perguntar "Reparar imagem do sistema (DISM /restorehealth)?"
if "!R!"=="S" DISM /online /cleanup-image /restorehealth

call :perguntar "Verificar arquivos do sistema (sfc /scannow)?"
if "!R!"=="S" sfc /scannow

call :perguntar "Otimizar todas as unidades (defrag /C /O)?"
if "!R!"=="S" defrag /C /O

echo.
echo ================= CONCLUIDO =================
pause
exit /b

:perguntar
set "R=N"
choice /c SN /n /m "%~1 (S/N): "
if %errorlevel%==1 set "R=S"
echo.
exit /b