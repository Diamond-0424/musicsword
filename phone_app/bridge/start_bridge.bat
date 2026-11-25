@echo off
chcp 65001 >nul
rem 直連 Surge XT 用：手機 /midi → loopMIDI "Sword"。沒有 loopMIDI 時可改用：start_bridge.bat --port-name Microsoft
py "%~dp0midi_bridge.py" %*
pause
