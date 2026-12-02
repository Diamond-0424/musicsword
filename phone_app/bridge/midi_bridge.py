#!/usr/bin/env python3
"""Musicsword 手機測試劍柄 — MIDI 橋接（只用 Python 標準函式庫，Windows）

手機 App 勾「直連 Surge XT」時，會把 MIDI 包成 OSC 送來：
    /midi  <status> <data1> <data2>     （三個 int）
    /ping                                 → 回覆 /pong <MIDI 埠名稱> 到手機的 :9001
    /state <json>                         ← TouchDesigner 每 100 ms 送一次目前的模式與和弦
本程式把 /midi 原封不動送進 loopMIDI 的虛擬埠（預設名稱含 "Sword"），Surge XT 從那裡收。

另外在 http://127.0.0.1:9003 開一個只給本機用的 HTTP 介面，讓音色實驗室網頁和 TD 溝通
（瀏覽器不能送 UDP）：
    GET /state                         → {"age": 距離 TD 上次回報幾毫秒, "state": TD 送來的 json}
    GET /cfg?mode=public&prog=0,4,5,3  → 轉成 OSC /cfg <名稱> <值> 送到 TD 的 :9000
                                         （也接受 key=0–2、style=glide|bow|hold、reset=1）

用法：
    py bridge\\midi_bridge.py              # 預設埠名 Sword、UDP 9002
    py bridge\\midi_bridge.py --list       # 列出所有 MIDI 輸出埠
    py bridge\\midi_bridge.py --port-name "loopMIDI Port"
"""
from __future__ import annotations

import argparse
import ctypes
import json
import socket
import struct
import sys
import threading
import time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PHONE_LED_PORT = 9001


# ---------------------------------------------------------------- MIDI（winmm）
class MidiOut:
    class _Caps(ctypes.Structure):
        _fields_ = [
            ("wMid", wintypes.WORD), ("wPid", wintypes.WORD),
            ("vDriverVersion", wintypes.UINT), ("szPname", wintypes.WCHAR * 32),
            ("wTechnology", wintypes.WORD), ("wVoices", wintypes.WORD),
            ("wNotes", wintypes.WORD), ("wChannelMask", wintypes.WORD),
            ("dwSupport", wintypes.DWORD),
        ]

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise SystemExit("這個橋接只支援 Windows（使用 winmm + loopMIDI）。")
        self.w = ctypes.WinDLL("winmm")
        self.w.midiOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.c_void_p, wintypes.UINT]
        self.w.midiOutOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT,
                                       ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
        self.w.midiOutShortMsg.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.w.midiOutReset.argtypes = [wintypes.HANDLE]
        self.w.midiOutClose.argtypes = [wintypes.HANDLE]
        self.h = wintypes.HANDLE()
        self.name = ""

    def ports(self) -> list[tuple[int, str]]:
        out = []
        for i in range(self.w.midiOutGetNumDevs()):
            caps = self._Caps()
            if self.w.midiOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                out.append((i, caps.szPname))
        return out

    def open(self, wanted: str) -> None:
        ports = self.ports()
        match = [(i, n) for i, n in ports if wanted.lower() in n.lower()]
        if not match:
            names = "、".join(n for _, n in ports) or "（沒有）"
            raise SystemExit(
                f"找不到名稱含「{wanted}」的 MIDI 輸出埠。\n"
                f"目前有：{names}\n"
                "請先開 loopMIDI、新增一條名為 Sword 的埠（td_surge_guide 第 7 節步驟 2），或用 --port-name 指定。")
        idx, self.name = match[0]
        r = self.w.midiOutOpen(ctypes.byref(self.h), idx, 0, 0, 0)
        if r != 0:
            raise SystemExit(f"開啟 MIDI 埠「{self.name}」失敗（錯誤碼 {r}）。是不是被別的程式獨占了？")

    def send(self, status: int, d1: int, d2: int) -> None:
        self.w.midiOutShortMsg(self.h, (status & 0xFF) | ((d1 & 0x7F) << 8) | ((d2 & 0x7F) << 16))

    def all_off(self) -> None:
        for ch in range(16):
            self.send(0xB0 | ch, 123, 0)  # All Notes Off
            self.send(0xE0 | ch, 0, 64)   # Pitch Bend 歸中

    def close(self) -> None:
        if self.h:
            self.all_off()
            self.w.midiOutReset(self.h)
            self.w.midiOutClose(self.h)


# ---------------------------------------------------------------- OSC
def _pad(b: bytes) -> bytes:
    return b + b"\0" * (4 - len(b) % 4)


def osc_message(addr: str, *args: str | int | float) -> bytes:
    tags, data = ",", b""
    for a in args:
        if isinstance(a, int):
            tags += "i"; data += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"; data += struct.pack(">f", a)
        else:
            tags += "s"; data += _pad(str(a).encode())
    return _pad(addr.encode()) + _pad(tags.encode()) + data


def _read_str(d: bytes, i: int) -> tuple[str, int]:
    j = d.index(b"\0", i)
    return d[i:j].decode(errors="replace"), (j + 4) & ~3


def osc_parse(d: bytes):
    """產生 (address, [args])；也處理 #bundle。"""
    if d.startswith(b"#bundle\0"):
        i = 16
        while i + 4 <= len(d):
            (size,) = struct.unpack(">i", d[i:i + 4])
            yield from osc_parse(d[i + 4:i + 4 + size])
            i += 4 + size
        return
    addr, i = _read_str(d, 0)
    tags, i = _read_str(d, i) if i < len(d) else (",", i)
    args: list = []
    for t in tags[1:]:
        if t == "i":
            args.append(struct.unpack(">i", d[i:i + 4])[0]); i += 4
        elif t == "f":
            args.append(struct.unpack(">f", d[i:i + 4])[0]); i += 4
        elif t == "h":
            args.append(struct.unpack(">q", d[i:i + 8])[0]); i += 8
        elif t == "d":
            args.append(struct.unpack(">d", d[i:i + 8])[0]); i += 8
        elif t == "s":
            s, i = _read_str(d, i); args.append(s)
    yield addr, args


def describe(status: int, d1: int, d2: int) -> str:
    kind, ch = status & 0xF0, (status & 0x0F) + 1
    if kind == 0x90 and d2 > 0:
        return f"ch{ch} Note On  {d1:3d} 力道 {d2}"
    if kind in (0x80, 0x90):
        return f"ch{ch} Note Off {d1:3d}"
    if kind == 0xB0:
        return f"ch{ch} CC{d1} = {d2}"
    if kind == 0xE0:
        return f"ch{ch} Pitch Bend {((d2 << 7) | d1) - 8192:+d}"
    return f"{status:02X} {d1} {d2}"


# ---------------------------------------------------------------- 網頁 ↔ TD
STATE = {"json": "", "t": 0.0}


def start_http(port: int, td_port: int) -> None:
    to_td = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            u = urlparse(self.path)
            if u.path == "/state":
                age = int((time.monotonic() - STATE["t"]) * 1000) if STATE["t"] else -1
                body = '{"age":%d,"state":%s}' % (age, STATE["json"] or "null")
            elif u.path == "/cfg":
                q = parse_qs(u.query)
                for k in ("mode", "prog", "key", "style", "reset"):
                    if k in q:
                        to_td.sendto(osc_message("/cfg", k, q[k][0]), ("127.0.0.1", td_port))
                body = json.dumps({"ok": True})
            else:
                self.send_error(404)
                return
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a) -> None:  # 不要每個請求都印
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="手機測試劍柄 → loopMIDI → Surge XT")
    ap.add_argument("--port-name", default="Sword", help="MIDI 輸出埠名稱（部分比對），預設 Sword")
    ap.add_argument("--udp", type=int, default=9002, help="接收手機 /midi 的 UDP 埠，預設 9002")
    ap.add_argument("--http", type=int, default=9003, help="給網頁用的本機 HTTP 埠，預設 9003")
    ap.add_argument("--td-port", type=int, default=9000, help="TouchDesigner 收 OSC 的埠，預設 9000")
    ap.add_argument("--list", action="store_true", help="列出 MIDI 輸出埠後結束")
    ap.add_argument("--quiet", action="store_true", help="不逐條印出 Note（CC、Pitch Bend 本來就不印）")
    args = ap.parse_args()

    midi = MidiOut()
    if args.list:
        for i, n in midi.ports():
            print(f"  [{i}] {n}")
        return
    midi.open(args.port_name)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", args.udp))
    sock.settimeout(0.5)
    start_http(args.http, args.td_port)

    print(f"MIDI 輸出：{midi.name}")
    print(f"等手機送 /midi 到這台電腦的 UDP {args.udp}（Ctrl+C 結束）")
    print("這台電腦可能的 IP：", ", ".join(_local_ips()) or "（查不到）")
    print(f"音色實驗室網頁用：http://127.0.0.1:{args.http}/state")
    print("第一次執行若跳出 Windows 防火牆，請按「允許」（私人網路）。\n")

    count, cc_count, last_report = 0, 0, time.monotonic()
    phone = None
    try:
        while True:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                data = None
            if data:
                if phone != addr[0] and not addr[0].startswith("127."):
                    phone = addr[0]
                    print(f"手機已連上：{phone}")
                try:
                    for address, a in osc_parse(data):
                        if address == "/midi" and len(a) >= 3:
                            s, d1, d2 = (int(x) for x in a[:3])
                            midi.send(s, d1, d2)
                            count += 1
                            if s & 0xF0 in (0x80, 0x90):
                                if not args.quiet:
                                    print("  " + describe(s, d1, d2))
                            else:
                                cc_count += 1
                        elif address == "/ping":
                            sock.sendto(osc_message("/pong", midi.name), (addr[0], PHONE_LED_PORT))
                        elif address == "/state" and a:
                            STATE["json"], STATE["t"] = str(a[0]), time.monotonic()
                        elif address == "/panic":
                            midi.all_off()
                except (ValueError, IndexError, struct.error):
                    pass  # 壞封包
            now = time.monotonic()
            if now - last_report >= 5 and count:
                print(f"[過去 5 秒] MIDI {count} 則（其中 CC／Pitch Bend {cc_count} 則）")
                count, cc_count, last_report = 0, 0, now
    except KeyboardInterrupt:
        print("\n結束：送出 All Notes Off")
    finally:
        midi.close()
        sock.close()


def _local_ips() -> list[str]:
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith(("127.", "169.254.")))


if __name__ == "__main__":
    main()
