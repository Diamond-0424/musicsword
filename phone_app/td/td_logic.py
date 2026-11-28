# Musicsword 動作判斷（TouchDesigner 版）：/project1/logic_src 這個 Text DAT 同步讀這個檔案，
# /project1/oscin_dat（OSC In DAT）每則訊息呼叫 onReceiveOSC，/project1/logic（Execute DAT）每一格呼叫 onFrameStart。
# 規則同 td_surge_guide.html 第 3–5 節，也跟手機 App 的 SwordEngine 一致：
#   仰角 → 五聲音階；劈 → ch1 Note；揮 → ch2 Note＋CC11/CC1；刺 → Pitch Bend；停 → CC11 淡出＋Note Off；
#   按鈕短按換音組、長按全部重來。同時把 /led/* 回傳給劍柄（手機）。
# 改這個檔案存檔後，TouchDesigner 會自動重新載入（狀態會歸零）。
import math
import os
import time
import traceback

# 'bridge'：MIDI 包成 OSC /midi 送到 midi_bridge.py（:9002）→ loopMIDI／Windows 內建合成器
# 'midiout'：用 midiout1（要先在 Dialogs → MIDI Device Mapper 把輸出指到 loopMIDI 的 Sword）
MIDI_ROUTE = 'bridge'

# strike：靜止時劈的門檻（線性加速度，單位 g）；strike_bow：揮動中的門檻。揮的時候劍身本來就有很大的加速度，
# 門檻跟靜止時一樣的話，揮一下就會連帶觸發好幾次劈（11/28 紀錄：291 次劈裡大多是揮動中力道 40–46 的誤判）。
CFG = dict(strike=2.4, strike_bow=3.4, thrust=1.2, share=0.75, swing_on=2.0, still=0.6, cc_scale=16.0, vel_scale=22.0, elev=60.0)
SETS = [('C 大調五聲', 60, [0, 2, 4, 7, 9]), ('A 小調五聲', 57, [0, 3, 5, 7, 10]),
        ('D 大調五聲', 62, [0, 2, 4, 7, 9]), ('E 都節音階', 64, [0, 1, 5, 7, 8])]
NAMES = 'C C# D D# E F F# G G# A A# B'.split()

S = dict(idx=5, set=0, speed=0.0, bowing=False, bow_note=-1, last_cc=0, still_since=-1.0, fade_start=-1.0,
         fade_from=0, refract=0.0, bend_start=-1.0, last_bend=8192, pending=[], btn=0, press_t=-1.0,
         long_fired=False, grav=[0.0, 0.0, 1.0], frames=0, midi=0, leds=0,
         action='—', actions=[], err='', last_status=0.0, chan_names=[])
STATUS = os.path.join(project.folder, 'td_live.txt')


def _now():
    return time.perf_counter() * 1000.0


# ---------------------------------------------------------------- 收 OSC
# oscin_dat（OSC In DAT）每收到「一則」訊息就呼叫 onReceiveOSC。
# 不用 OSC In CHOP 判斷，是因為 CHOP 每格只留最後一個值：Wi-Fi 常把封包一批一批送到，
# 只有 30 ms 的「劈」尖峰會被同一批後面的封包蓋掉。
IN = dict(angle=[0.0, 0.0], gyro=[0.0, 0.0, 0.0], acc=[0.0, 0.0, 1.0], btn=0.0, n=0, btn_events=[])
PEAK = dict(lin=[0.0, 0.0, 0.0], lm=0.0, thrust=False)  # 這一格裡最強的一下


def _feed_acc(acc):
    # 劍身方向（x）的重力分量直接用仰角算：sin(pitch)，轉得再快都準；y、z 用低通濾波估計。
    g = S['grav']
    g[0] = math.sin(math.radians(IN['angle'][0]))
    cur = [acc[i] - g[i] for i in range(3)]
    for i in (1, 2):
        g[i] += (acc[i] - g[i]) * 0.05
    m = math.sqrt(sum(x * x for x in cur))
    is_thrust = cur[0] > CFG['thrust'] and cur[0] / max(m, 1e-3) >= CFG['share']
    if (is_thrust and not PEAK['thrust']) or (is_thrust == PEAK['thrust'] and m > PEAK['lm']):
        PEAK.update(lin=cur, lm=m, thrust=is_thrust)


def _on_osc(address, args):
    vals = [float(a) for a in args if isinstance(a, (int, float))]
    IN['n'] += 1
    a = address.rstrip('/')
    if a == '/sword/angle' and len(vals) >= 2:
        IN['angle'] = vals[:2]
    elif a == '/sword/gyro' and len(vals) >= 3:
        IN['gyro'] = vals[:3]
    elif a == '/sword/acc' and len(vals) >= 3:
        IN['acc'] = vals[:3]
        _feed_acc(vals[:3])
    elif a == '/sword/btn' and vals:
        IN['btn'] = vals[0]
        IN['btn_events'].append(vals[0] > 0.5)  # 按下、放開可能落在同一格，所以逐則記下來


def onReceiveOSC(*args, **kwargs):
    # 官方簽名：onReceiveOSC(dat, rowIndex, message, byteData, timeStamp, address, args, peer)
    address, values = kwargs.get('address'), kwargs.get('args')
    if address is None and len(args) >= 7:
        address, values = args[5], args[6]
    if address is None:
        return
    try:
        _on_osc(address, values or [])
    except Exception:  # noqa: BLE001
        S['err'] = traceback.format_exc()[-600:]
    return


def _show():
    """把目前的數值寫進 sword_vals（Constant CHOP），trail1 會畫出曲線。"""
    c = op('sword_vals')
    if c is None:
        return
    v = IN['angle'] + IN['gyro'] + IN['acc'] + [S['speed'], S['last_cc'] / 127.0]
    for i, x in enumerate(v):
        p = getattr(c.par, 'const{}value'.format(i), None)
        if p is not None:
            p.val = x


# ---------------------------------------------------------------- 輸出
def _midi(s, d1, d2):
    S['midi'] += 1
    d1, d2 = int(d1) & 127, int(d2) & 127
    if MIDI_ROUTE == 'bridge':
        op('oscout_bridge').sendOSC('/midi', [int(s), d1, d2])
        return
    m, ch, k = op('midiout1'), (s & 15) + 1, s & 0xF0
    if k == 0x90:
        m.sendNoteOn(ch, d1, d2)
    elif k == 0x80:
        m.sendNoteOff(ch, d1)
    elif k == 0xB0:
        m.sendControl(ch, d1, d2)
    elif k == 0xE0:
        m.sendPitchBend(ch, ((d2 << 7) | d1))


def _led(addr, v):
    S['leds'] += 1
    op('oscout_led').sendOSC(addr, [float(v)])


def _note_on(ch, n, v): _midi(0x90 | (ch - 1), n, v)
def _note_off(ch, n): _midi(0x80 | (ch - 1), n, 0)
def _cc(ch, c, v): _midi(0xB0 | (ch - 1), c, v)
def _bend(ch, v14): _midi(0xE0 | (ch - 1), v14 & 127, (v14 >> 7) & 127)


def _note_of(i):
    _, root, steps = SETS[S['set']]
    return root + 12 * (i // len(steps)) + steps[i % len(steps)]


def _name(n):
    return '{}{}'.format(NAMES[n % 12], n // 12 - 1)


def _hue(n):
    return min(1.0, max(0.0, (n - SETS[S['set']][1]) / 24.0))


def _cc_of(sp):
    return max(0, min(127, int(round(sp * CFG['cc_scale']))))


COUNTS = {}


def _act(s):
    k = s.split('：')[0]
    COUNTS[k] = COUNTS.get(k, 0) + 1
    S['action'] = s
    S['actions'] = ([time.strftime('%H:%M:%S ') + s] + S['actions'])[:25]


def _all_off():
    for _, st, n in S['pending']:
        _midi(st, n, 0)
    S['pending'] = []
    if S['bow_note'] >= 0:
        _note_off(2, S['bow_note'])
    for ch in (1, 2):
        _cc(ch, 11, 0); _cc(ch, 123, 0); _bend(ch, 8192)
    S.update(bowing=False, bow_note=-1, last_cc=0, fade_start=-1.0, still_since=-1.0, bend_start=-1.0, last_bend=8192)
    _led('/led/level', 0)


# ---------------------------------------------------------------- 每一格
def _step():
    now = _now()
    angle, gyro, btn = IN['angle'], IN['gyro'], IN['btn']
    lin, lm, thrusting = PEAK['lin'], PEAK['lm'], PEAK['thrust']
    PEAK.update(lin=[0.0, 0.0, 0.0], lm=0.0, thrust=False)

    r = CFG['elev']
    fidx = (min(r, max(-r, angle[0])) + r) / (2 * r) * 10
    if abs(fidx - S['idx']) > 0.65:
        S['idx'] = max(0, min(10, int(round(fidx))))
    note = _note_of(S['idx'])
    S['speed'] += (math.sqrt(sum(x * x for x in gyro)) - S['speed']) * 0.25
    sp = S['speed']

    # 劈／刺
    if now >= S['refract']:
        if thrusting and sp < 3:
            S['bend_start'] = now
            if not S['bowing']:
                _note_on(1, note, 100)
                S['pending'].append((now + 600, 0x80, note))
            _led('/led/thrust', 1)
            _act('刺：Pitch Bend 往上滑')
            S['refract'] = now + 300
        elif lm > (CFG['strike_bow'] if S['bowing'] else CFG['strike']):
            vel = max(1, min(127, int(round(lm * CFG['vel_scale']))))
            _note_on(1, note, vel)
            S['pending'].append((now + 120, 0x80, note))
            _led('/led/hue', _hue(note)); _led('/led/flash', vel / 127.0)
            _act('劈：{} 力道 {}'.format(_name(note), vel))
            S['refract'] = now + 180

    # 揮／停
    if not S['bowing']:
        if sp > CFG['swing_on']:
            c = _cc_of(sp)
            _cc(2, 11, c); _cc(2, 1, c); _note_on(2, note, 90)
            S.update(bowing=True, bow_note=note, last_cc=c, still_since=-1.0, fade_start=-1.0)
            _led('/led/hue', _hue(note)); _led('/led/level', c / 127.0)
            _act('揮：{} CC11={}'.format(_name(note), c))
    else:
        if note != S['bow_note']:
            _note_on(2, note, 90); _note_off(2, S['bow_note'])
            S['bow_note'] = note
            _led('/led/hue', _hue(note))
        if sp < CFG['still']:
            if S['still_since'] < 0:
                S['still_since'] = now
        else:
            S['still_since'] = -1.0; S['fade_start'] = -1.0
        if S['fade_start'] < 0 and S['still_since'] >= 0 and now - S['still_since'] > 250:
            S['fade_start'] = now; S['fade_from'] = S['last_cc']
            _act('停：聲音淡出')
        c = S['last_cc']
        if S['fade_start'] >= 0:
            k = min(1.0, (now - S['fade_start']) / 400.0)
            c = int(round(S['fade_from'] * (1 - k)))
            if k >= 1:
                _cc(2, 11, 0); _cc(2, 1, 0); _note_off(2, S['bow_note'])
                S.update(bowing=False, bow_note=-1, last_cc=0, fade_start=-1.0, still_since=-1.0)
                _led('/led/level', 0)
        else:
            c = _cc_of(sp)
        if S['bowing'] and c != S['last_cc']:
            _cc(2, 11, c); _cc(2, 1, c)
            if abs(c - S['last_cc']) >= 3 or c == 0:
                _led('/led/level', c / 127.0)
            S['last_cc'] = c

    # 刺的滑音
    if S['bend_start'] >= 0:
        t = now - S['bend_start']
        v = t / 120 if t < 120 else (1 - (t - 120) / 400 if t < 520 else 0)
        b = 8192 + int(round(v * 8191))
        if t >= 520:
            b = 8192; S['bend_start'] = -1.0
        if abs(b - S['last_bend']) >= 64 or (b == 8192 and S['last_bend'] != 8192):
            _bend(1, b); _bend(2, b)
            S['last_bend'] = b

    # 延後的 Note Off
    due = [p for p in S['pending'] if p[0] <= now]
    if due:
        S['pending'] = [p for p in S['pending'] if p[0] > now]
        for _, st, n in due:
            _midi(st, n, 0)

    # 按鈕（逐個邊緣處理）
    events, IN['btn_events'] = IN['btn_events'], []
    for pressed in events:
        if pressed and not S['btn']:
            S['press_t'] = now; S['long_fired'] = False
        elif not pressed and S['btn'] and not S['long_fired']:
            S['set'] = (S['set'] + 1) % len(SETS)
            _act('短按：換音組 → ' + SETS[S['set']][0])
        S['btn'] = 1 if pressed else 0
    if S['btn'] and not S['long_fired'] and S['press_t'] >= 0 and now - S['press_t'] >= 600:
        S['long_fired'] = True
        _all_off(); S['set'] = 0
        _act('長按：全部重來')


def _status():
    t = _now()
    if t - S['last_status'] < 1000:
        return
    dt = (t - S['last_status']) / 1000.0 if S['last_status'] else 1.0
    S['last_status'] = t
    lines = [
        '更新 {}'.format(time.strftime('%H:%M:%S')),
        '畫格 {:.0f} fps　收到 OSC {:.0f} 則/秒（手機每秒約 400 則）'.format(S['frames'] / dt, IN['n'] / dt),
        'MIDI 送出 {:.0f} 則/秒（{}）　燈光 {:.0f} 則/秒'.format(S['midi'] / dt, MIDI_ROUTE, S['leds'] / dt),
        '仰角 {:.1f}°　側傾 {:.1f}°　按鈕 {:.0f}'.format(IN['angle'][0], IN['angle'][1], IN['btn']),
        '音組 {}　第 {} 格 {}　揮速 {:.2f}　揮動中 {}'.format(
            SETS[S['set']][0], S['idx'], _name(_note_of(S['idx'])), S['speed'], S['bowing']),
        '錯誤：' + (S['err'] or '無'),
        '累計（存檔重新載入後歸零）：' + '　'.join('{} {}'.format(k, v) for k, v in sorted(COUNTS.items())),
        '--- 最近動作 ---',
    ] + S['actions']
    S['frames'] = S['midi'] = S['leds'] = 0
    IN['n'] = 0
    try:
        with open(STATUS, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    except OSError:
        pass


def onFrameStart(frame):
    S['frames'] += 1
    try:
        _step()
        _show()
    except Exception:  # noqa: BLE001
        S['err'] = traceback.format_exc()[-600:]
    _status()
    return
