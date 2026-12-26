@echo off
title Codebase Intelligence
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -IA %*
if errorlevel 1 pause
