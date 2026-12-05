@echo off
cd /d "%~dp0"
title Oto Git Esitleme - Cari Mutabakat
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0auto-git-sync.ps1"
pause
