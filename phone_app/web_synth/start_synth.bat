@echo off
rem 音樂劍音色實驗室：在本機 http://localhost:8765 開網頁（Web MIDI 要用 localhost 或 https 才能用）
cd /d "%~dp0"
start "" http://localhost:8765/
py -m http.server 8765 --bind 127.0.0.1
