@echo off
chcp 65001 >nul
setlocal
rem Musicsword 一鍵開啟：loopMIDI → midi_bridge → 音色網頁（Chrome）→ TouchDesigner
rem   start_all.bat          用網頁音色發聲（預設）
rem   start_all.bat surge    改用 Surge XT 發聲，不開網頁（兩個同時開，每個音會響兩次）
rem 已經在跑的程式不會重開。

set "ROOT=%~dp0"
set "LOOPMIDI=C:\Program Files (x86)\Tobias Erichsen\loopMIDI\loopMIDI.exe"
set "TD=C:\Program Files\Derivative\TouchDesigner\bin\TouchDesigner.exe"
set "SURGE=C:\Program Files\Surge Synth Team\Surge XT\Surge XT.exe"
set "CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe"
set "URL=http://localhost:8765/"

echo [1/4] loopMIDI（虛擬 MIDI 埠 Sword）
tasklist /fi "imagename eq loopMIDI.exe" | find /i "loopMIDI.exe" >nul
if errorlevel 1 (
    start "" "%LOOPMIDI%"
    rem 等 loopMIDI 把 Sword 埠建好，bridge 才找得到
    timeout /t 3 /nobreak >nul
) else echo       已經在跑

echo [2/4] midi_bridge（TD → MIDI，:9002 收、:9003 給網頁）
netstat -ano -p udp | find ":9002 " >nul
if errorlevel 1 (
    start "Musicsword midi_bridge" cmd /k py "%ROOT%bridge\midi_bridge.py"
) else echo       已經在跑

if /i "%~1"=="surge" (
    echo [3/4] Surge XT
    tasklist /fi "imagename eq Surge XT.exe" | find /i "Surge XT.exe" >nul
    if errorlevel 1 ( start "" "%SURGE%" ) else echo       已經在跑
) else (
    echo [3/4] 音色網頁 %URL%
    netstat -ano -p tcp | find "127.0.0.1:8765 " >nul
    if errorlevel 1 start "Musicsword 音色網頁伺服器" /min /d "%ROOT%web_synth" cmd /k py -m http.server 8765 --bind 127.0.0.1
    timeout /t 1 /nobreak >nul
    rem Web MIDI 要用 Chrome 或 Edge；沒有 Chrome 時用預設瀏覽器
    if exist "%CHROME%" ( start "" "%CHROME%" "%URL%" ) else start "" "%URL%"
)

echo [4/4] TouchDesigner
tasklist /fi "imagename eq TouchDesigner.exe" | find /i "TouchDesigner.exe" >nul
if errorlevel 1 ( start "" "%TD%" "%ROOT%td\musicsword_phone_test.toe" ) else echo       已經在跑

echo.
echo 全部開好了。接下來：
echo   1. 手機和筆電在同一個網路（建議筆電開熱點），App 填筆電 IP，勾「感測器 OSC → TouchDesigner」
echo   2. 網頁第一次會問 MIDI 權限，按「允許」，再按一下網頁讓聲音開始
echo   3. 收工時關掉 midi_bridge 和音色網頁伺服器兩個黑色視窗
timeout /t 15
