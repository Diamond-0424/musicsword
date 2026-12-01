# Musicsword 動作判斷（TouchDesigner 版）：/project1/logic_src 這個 Text DAT 同步讀這個檔案，
# /project1/oscin_dat（OSC In DAT）每則訊息呼叫 onReceiveOSC，/project1/logic（Execute DAT）每一格呼叫 onFrameStart。
# 規則同 td_surge_guide.html 第 3–5 節，也跟手機 App 的 SwordEngine 一致：
#   劈 → ch1 刷和弦（唯一的觸發式動作）；其餘都是連續控制（spec.md 第 2 節）：
#   旋律 ch2 的音量＝轉速＋前後移動速度，仰角選音、換音滑過去，前後速度 → Pitch Bend（刺／顫音），橫揮直揮 → CC71 音色；
#   按鈕短按換音組、長按全部重來。同時把 /led/* 回傳給劍柄（手機）。
# 改這個檔案存檔後，TouchDesigner 會自動重新載入（狀態會歸零）。
import json
import math
import os
import time
import traceback

# 'bridge'：MIDI 包成 OSC /midi 送到 midi_bridge.py（:9002）→ loopMIDI／Windows 內建合成器
# 'midiout'：用 midiout1（要先在 Dialogs → MIDI Device Mapper 把輸出指到 loopMIDI 的 Sword）
MIDI_ROUTE = 'bridge'

# strike：靜止時劈的門檻（線性加速度，單位 g）；strike_bow：揮動中的門檻。揮的時候劍身本來就有很大的加速度，
# 門檻跟靜止時一樣的話，揮一下就會連帶觸發好幾次劈（11/28 紀錄：291 次劈裡大多是揮動中力道 40–46 的誤判）。
# roll_range：表演模式手腕左右各轉幾度用來選和弦；roll_sign：左右顛倒時改成 -1.0
# dead：旋律的靜音區（轉速 rad/s，加上前後速度換算後），低於它完全安靜；thrust_k：前後速度 1 m/s 算成多少轉速；
# vf_full：前後速度多少 m/s 算滑到底（往前＝音色的滑音範圍，往後＝往下的範圍）；vf_tau／vf_rest：速度估計的遺忘時間（秒，加速中／沒在加速）；
# cent_r：手腕到手機的距離估計（m），用來扣掉揮動的向心加速度；acc_dead：劍身方向小於這個加速度（g）不積分；off_ms：音量歸零多久才放掉音；
# vib_from／vib_span：揮速從多少開始、再加多少時，滑音只剩快速來回的部分；vib_tau：多慢的變化算偏移（秒）；
# bend_dead：前後速度（m/s）低於它不滑音；bend_dead_swing：揮到底時這個門檻再加多少（揮的時候雜訊大，不加的話音高會亂抖）；
# up_rate：劈的瞬間仰角每秒往上變多少度以上算上刷，其餘（往下、橫劈）都算下刷
CFG = dict(strike=2.4, strike_bow=3.4, thrust=1.2, share=0.75, dead=0.3, thrust_k=4.0, vf_full=1.2, vf_tau=0.4, vf_rest=0.1, cent_r=0.25, vib_tau=0.12, bend_dead=0.15, bend_dead_swing=0.2, vib_from=0.8, vib_span=1.5,
           acc_dead=0.04, off_ms=80, up_rate=40.0, cc_scale=16.0, vel_scale=22.0,
           elev=60.0, roll_range=45.0, roll_sign=1.0)

# 規格見 repo 根目錄 spec.md：劈＝刷和弦（ch1），揮與刺都是旋律（ch2）；ch3 不再使用，只在全部停止時清掉
CH_CHORD, CH_BOW, CH_THRUST = 1, 2, 3
KEYS = [('C 大調', 60, 'major'), ('A 小調', 57, 'minor'), ('D 大調', 62, 'major')]
SCALE = dict(major=[0, 2, 4, 5, 7, 9, 11], minor=[0, 2, 3, 5, 7, 8, 10])   # 順階和弦用
PENTA = dict(major=[0, 2, 4, 7, 9], minor=[0, 3, 5, 7, 10])               # 旋律用
ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII']
ROLL_SLOTS = [1, 3, 0, 4, 5]   # 表演模式：手腕由左到右 ii IV I V vi（音階第幾級，0 起算）
DEFAULT_PROG = [0, 4, 5, 3]    # 路人模式預設 I–V–vi–IV（C 大調是 C–G–Am–F）
NAMES = 'C C# D D# E F F# G G# A A# B'.split()

S = dict(idx=5, key=0, mode='public', prog=list(DEFAULT_PROG), pi=0, slot=2, last_state=0.0, speed=0.0, bowing=False, bow_note=-1, last_cc=0,
         zero_since=-1.0, vert=0.0, bend_max=0.0, last_vert=-1, last_glide=-1, last_vibw=-1, refract=0.0, last_bend=8192, pending=[], btn=0, press_t=-1.0,
         long_fired=False, grav=[0.0, 0.0, 1.0], frames=0, midi=0, leds=0,
         action='—', actions=[], err='', last_status=0.0, chan_names=[])
STATUS = os.path.join(project.folder, 'td_live.txt')


def _now():
    return time.perf_counter() * 1000.0


# ---------------------------------------------------------------- 收 OSC
# oscin_dat（OSC In DAT）每收到「一則」訊息就呼叫 onReceiveOSC。
# 不用 OSC In CHOP 判斷，是因為 CHOP 每格只留最後一個值：Wi-Fi 常把封包一批一批送到，
# 只有 30 ms 的「劈」尖峰會被同一批後面的封包蓋掉。
IN = dict(angle=[0.0, 0.0], gyro=[0.0, 0.0, 0.0], acc=[0.0, 0.0, 1.0], btn=0.0, n=0, btn_events=[],
          vf=0.0, vf_lp=0.0, erate=0.0, epeak=0.0)   # vf：前後速度 m/s（往前為正）；erate：仰角變化 °/s；epeak：最近最大的 erate（判斷上刷下刷）
DT = 0.01   # 手機每 10 ms 送一批，Wi-Fi 會一批一批到，所以照則數算時間，不用收到的時刻
PEAK = dict(lin=[0.0, 0.0, 0.0], lm=0.0, thrust=False)  # 這一格裡最強的一下


def _feed_acc(acc):
    # 劍身方向（x）的重力分量直接用仰角算：sin(pitch)，轉得再快都準；y、z 用低通濾波估計。
    g = S['grav']
    g[0] = math.sin(math.radians(IN['angle'][0]))
    cur = [acc[i] - g[i] for i in range(3)]
    for i in (1, 2):
        g[i] += (acc[i] - g[i]) * 0.05
    m = math.sqrt(sum(x * x for x in cur))
    # 前後速度：劍身方向的加速度積分，加上遺忘，避免誤差越積越大。往前推是正、往後拉是負，小幅前後晃就是來回擺動
    # 揮的時候手腕是圓心，劍柄會受到往後（-x）的向心加速度 ω²r，不扣掉的話每次快揮都會被當成往後拉
    w = IN['gyro']
    ax = cur[0] + (w[1] * w[1] + w[2] * w[2]) * CFG['cent_r'] / 9.81
    ax = ax if abs(ax) > CFG['acc_dead'] else 0.0
    # 手沒在加速（推完、拉完）時遺忘得快一點，刺完音高才會馬上回來，不會往下沉一段
    IN['vf'] = (IN['vf'] + ax * 9.81 * DT) * math.exp(-DT / (CFG['vf_tau'] if ax else CFG['vf_rest']))
    IN['vf_lp'] += (IN['vf'] - IN['vf_lp']) * (DT / CFG['vib_tau'])   # 前後速度的慢變化，揮的時候要濾掉
    is_thrust = cur[0] > CFG['thrust'] and cur[0] / max(m, 1e-3) >= CFG['share']
    if (is_thrust and not PEAK['thrust']) or (is_thrust == PEAK['thrust'] and m > PEAK['lm']):
        PEAK.update(lin=cur, lm=m, thrust=is_thrust)


def _on_osc(address, args):
    vals = [float(a) for a in args if isinstance(a, (int, float))]
    IN['n'] += 1
    a = address.rstrip('/')
    if a == '/sword/angle' and len(vals) >= 2:
        er = (vals[0] - IN['angle'][0]) / DT
        IN['erate'] += (er - IN['erate']) * 0.3
        IN['angle'] = vals[:2]
    elif a == '/sword/gyro' and len(vals) >= 3:
        IN['gyro'] = vals[:3]
    elif a == '/sword/acc' and len(vals) >= 3:
        IN['acc'] = vals[:3]
        _feed_acc(vals[:3])
    elif a == '/sword/btn' and vals:
        IN['btn'] = vals[0]
        IN['btn_events'].append(vals[0] > 0.5)  # 按下、放開可能落在同一格，所以逐則記下來
    elif a == '/cfg' and len(args) >= 2:          # 網頁經 midi_bridge 轉來的設定
        _cfg(str(args[0]), str(args[1]))


def _cfg(k, v):
    if k == 'mode' and v in ('public', 'perform') and v != S['mode']:
        S['mode'] = v
        _act('模式 → ' + ('路人' if v == 'public' else '表演'))
    elif k == 'prog':
        p = [int(x) for x in v.split(',') if x.strip().isdigit() and int(x) < 7]
        if p and p != S['prog']:
            S['prog'], S['pi'] = p, 0
            _act('和弦進行 → ' + '–'.join(_chord_name(d)[0] for d in p))
    elif k == 'key' and v.isdigit() and int(v) < len(KEYS) and int(v) != S['key']:
        S['key'] = int(v)
        _act('換調 → ' + _key()[0])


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


def _key():
    return KEYS[S['key']]


def _note_of(i):
    _, root, q = _key()
    steps = PENTA[q]
    return root + 12 * (i // len(steps)) + steps[i % len(steps)]


def _deg_semi(deg):
    '''音階第 deg 級（0 起算，可以超過 6）離調根音幾個半音。'''
    sc = SCALE[_key()[2]]
    return sc[deg % 7] + 12 * (deg // 7)


def _chord_deg():
    if S['mode'] == 'perform':
        return ROLL_SLOTS[S['slot']]
    return S['prog'][S['pi'] % len(S['prog'])]


def _chord_notes(deg):
    '''低八度根音＋三和弦，三和弦的根音放在 C3–B3（48–59）。'''
    root = _key()[1] + _deg_semi(deg)
    r = root
    while r >= 60:
        r -= 12
    while r < 48:
        r += 12
    off = r - root
    return [r - 12, r, _key()[1] + _deg_semi(deg + 2) + off, _key()[1] + _deg_semi(deg + 4) + off]


def _chord_name(deg):
    root = _key()[1] + _deg_semi(deg)
    third, fifth = _deg_semi(deg + 2) - _deg_semi(deg), _deg_semi(deg + 4) - _deg_semi(deg)
    rom = ROMAN[deg % 7]
    if fifth == 6:
        return NAMES[root % 12] + '°', rom.lower() + '°'
    if third == 3:
        return NAMES[root % 12] + 'm', rom.lower()
    return NAMES[root % 12], rom


def _name(n):
    return '{}{}'.format(NAMES[n % 12], n // 12 - 1)


def _hue(n):
    return min(1.0, max(0.0, (n - _key()[1]) / 24.0))


def _cc_of(level):
    return max(0, min(127, int(round((level - CFG['dead']) * CFG['cc_scale']))))


def _send_vert():
    v = int(round(S['vert'] * 127))
    if abs(v - S['last_vert']) >= 3:
        _cc(CH_BOW, 71, v); S['last_vert'] = v


def _send_glide(sp):
    '''CC5：換格滑音的倍率，64＝音色原本的滑音時間；揮越快越小（滑得越快）。'''
    g = max(8, min(127, int(round(64 * 3.0 / (sp + 1.0)))))
    if g != S['last_glide']:
        _cc(CH_BOW, 5, g); S['last_glide'] = g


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
        _note_off(CH_BOW, S['bow_note'])
    for ch in (CH_CHORD, CH_BOW, CH_THRUST):
        _cc(ch, 11, 0); _cc(ch, 123, 0); _bend(ch, 8192)
    S.update(bowing=False, bow_note=-1, last_cc=0, zero_since=-1.0, last_bend=8192, last_vert=-1, last_glide=-1, last_vibw=-1)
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
    # 只算劍身擺動（y、z 軸）；繞劍身自轉（x 軸，扭手腕、表演模式選和弦）不算揮
    S['speed'] += (math.sqrt(gyro[1] * gyro[1] + gyro[2] * gyro[2]) - S['speed']) * 0.25
    sp = S['speed']

    # 表演模式：手腕側傾選和弦（遲滯 0.15 格，避免在兩格交界來回跳）
    rr = CFG['roll_range']
    froll = (min(rr, max(-rr, angle[1] * CFG['roll_sign'])) + rr) / (2 * rr) * len(ROLL_SLOTS)
    if abs(froll - (S['slot'] + 0.5)) > 0.65:
        new = max(0, min(len(ROLL_SLOTS) - 1, int(froll)))
        if new != S['slot']:
            S['slot'] = new
            if S['mode'] == 'perform':
                _led('/led/hue', ROLL_SLOTS[new] / 7.0)

    # 最近 150 ms 裡仰角變化最快的一下（帶正負號），劈的時候看它判斷上刷、下刷
    er = IN['erate']
    IN['epeak'] = er if abs(er) > abs(IN['epeak']) else IN['epeak'] * 0.85

    # 劈：唯一的觸發式動作。往前刺的那一下不算劈（刺由下面的連續滑音處理）
    if now >= S['refract']:
        if thrusting and sp < 3:
            _act('刺：前後速度 {:+.2f} m/s'.format(IN['vf']))
            S['refract'] = now + 300
        elif lm > (CFG['strike_bow'] if S['bowing'] else CFG['strike']):
            vel = max(1, min(127, int(round(lm * CFG['vel_scale']))))
            deg = _chord_deg()
            notes = _chord_notes(deg)            # 由低到高；網頁依收到的順序和音色的刷弦間隔錯開
            up = IN['epeak'] > CFG['up_rate']    # 劍尖往天空走＝上刷；往地面走、橫劈都算下刷
            if up:
                notes = notes[::-1]
                vel = max(1, int(round(vel * 0.75)))   # 上刷較輕；網頁的尾音長度跟著力道，所以也較短
            for n in notes:
                _note_on(CH_CHORD, n, vel)
                S['pending'].append((now + 120, 0x80 | (CH_CHORD - 1), n))
            _led('/led/hue', deg / 7.0); _led('/led/flash', vel / 127.0)
            _act('劈：{}（{}）{} 力道 {}'.format(_chord_name(deg)[0], _chord_name(deg)[1], '上刷' if up else '下刷', vel))
            S['refract'] = now + 180

    # 旋律：音量＝轉速＋前後速度，沒有起始門檻也沒有固定淡出，聲音一直跟著手走
    vf = IN['vf']
    c = _cc_of(sp + CFG['thrust_k'] * abs(vf) * (1.0 - min(1.0, sp / 2.0)))   # 揮的時候前後速度多半是雜訊，不加進音量
    # 橫揮（仰角幾乎不變）＝0，直揮（轉動全在仰角上）＝1，斜揮介於中間；音色混合交給網頁（CC71）
    vt = min(1.0, abs(math.radians(er)) / max(sp, 0.3)) if sp > CFG['dead'] else S['vert']
    S['vert'] += (vt - S['vert']) * 0.2
    if c > 0:
        S['zero_since'] = -1.0
        if not S['bowing']:
            _cc(CH_BOW, 11, c); _cc(CH_BOW, 1, c)
            S['last_cc'] = c
            _send_vert(); _send_glide(sp)
            _note_on(CH_BOW, note, 90)
            S.update(bowing=True, bow_note=note)
            _led('/led/hue', _hue(note)); _led('/led/level', c / 127.0)
            _act('揮：{} CC11={}'.format(_name(note), c))
        elif note != S['bow_note']:
            _send_glide(sp)                     # 揮越快，滑到下一格越快
            _note_on(CH_BOW, note, 90); _note_off(CH_BOW, S['bow_note'])
            S['bow_note'] = note
            _led('/led/hue', _hue(note))
    elif S['bowing']:
        if S['zero_since'] < 0:
            S['zero_since'] = now
        elif now - S['zero_since'] >= CFG['off_ms']:   # 歸零一小段才放掉音，避免在靜音區邊緣反覆起音
            _cc(CH_BOW, 11, 0); _cc(CH_BOW, 1, 0); _note_off(CH_BOW, S['bow_note'])
            S.update(bowing=False, bow_note=-1, last_cc=0, zero_since=-1.0)
            _led('/led/level', 0)
            _act('停：安靜')
    if S['bowing']:
        if c != S['last_cc']:
            _cc(CH_BOW, 11, c); _cc(CH_BOW, 1, c)
            if abs(c - S['last_cc']) >= 3 or c == 0:
                _led('/led/level', c / 127.0)
            S['last_cc'] = c
        _send_vert()

    # 刺／顫音：前後速度直接換成 Pitch Bend（往前推往上、往後拉往下，範圍由網頁音色決定）。
    # 揮的時候手臂伸縮、離心力都會讓劍身方向有加速度，所以揮得越快，越只保留快速來回的部分（顫音），慢的偏移濾掉
    w = max(0.0, min(1.0, (sp - CFG['vib_from']) / CFG['vib_span']))
    v = vf - w * IN['vf_lp']
    # CC77：揮的成分（0＝沒在揮，Pitch Bend 照音色的滑音範圍；127＝揮到底，網頁把它限制在「揮的時候顫音上限」音分內）
    vw = int(round(w * 127))
    if abs(vw - S['last_vibw']) >= 4 or (vw in (0, 127) and vw != S['last_vibw']):
        _cc(CH_BOW, 77, vw); S['last_vibw'] = vw
    d = CFG['bend_dead'] + w * CFG['bend_dead_swing']   # 手的小晃動和雜訊不算，要刻意晃才有顫音
    v = math.copysign(max(0.0, abs(v) - d), v)
    k = max(-1.0, min(1.0, v / (CFG['vf_full'] - d)))
    b = 8192 + int(round(k * (8191 if k > 0 else 8192)))
    if abs(b - S['last_bend']) >= 32 or (b == 8192 and S['last_bend'] != 8192):
        _bend(CH_BOW, b)                        # 刺只滑旋律，和弦不滑
        S['bend_max'] = max(S['bend_max'], abs(b - 8192) / 8192.0)
        S['last_bend'] = b
        if b > 8192 + 2048:
            _led('/led/thrust', 1)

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
            if S['mode'] == 'public':
                S['pi'] = (S['pi'] + 1) % len(S['prog'])
                _led('/led/hue', _chord_deg() / 7.0)
                _act('短按：換和弦 → ' + _chord_name(_chord_deg())[0])
            else:
                S['key'] = (S['key'] + 1) % len(KEYS)
                _act('短按：換調 → ' + _key()[0])
        S['btn'] = 1 if pressed else 0
    if S['btn'] and not S['long_fired'] and S['press_t'] >= 0 and now - S['press_t'] >= 600:
        S['long_fired'] = True
        _all_off(); S['key'] = 0; S['pi'] = 0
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
        '前後速度 {:+.2f} m/s　仰角變化 {:+.0f}°/s　直揮比例 {:.2f}　CC11 {}　這一秒滑音最大 {:.0%}'.format(
            IN['vf'], IN['erate'], S['vert'], S['last_cc'], S['bend_max']),
        '模式 {}　{}　和弦 {}（{}）　旋律第 {} 格 {}　揮速 {:.2f}　揮動中 {}'.format(
            '路人' if S['mode'] == 'public' else '表演', _key()[0], _chord_name(_chord_deg())[0],
            _chord_name(_chord_deg())[1], S['idx'], _name(_note_of(S['idx'])), S['speed'], S['bowing']),
        '錯誤：' + (S['err'] or '無'),
        '累計（存檔重新載入後歸零）：' + '　'.join('{} {}'.format(k, v) for k, v in sorted(COUNTS.items())),
        '--- 最近動作 ---',
    ] + S['actions']
    S['frames'] = S['midi'] = S['leds'] = 0
    S['bend_max'] = 0.0
    IN['n'] = 0
    try:
        with open(STATUS, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    except OSError:
        pass


def _push_state():
    '''每 100 ms 把目前的模式與和弦送給 midi_bridge，網頁從 bridge 的 /state 讀。'''
    t = _now()
    if t - S['last_state'] < 100:
        return
    S['last_state'] = t
    n = len(S['prog'])
    st = dict(mode=S['mode'], key=S['key'], keys=[k[0] for k in KEYS],
              chord=_chord_name(_chord_deg())[0], roman=_chord_name(_chord_deg())[1],
              chordNotes=_chord_notes(_chord_deg()),
              prog=S['prog'], pi=S['pi'] % n, progNames=[_chord_name(d)[0] for d in S['prog']],
              next=_chord_name(S['prog'][(S['pi'] + 1) % n])[0] if S['mode'] == 'public' else '',
              diatonic=[list(_chord_name(d)) for d in range(7)],
              slots=[_chord_name(d)[0] for d in ROLL_SLOTS], slot=S['slot'],
              melody=_name(_note_of(S['idx'])), bowing=S['bowing'])
    op('oscout_bridge').sendOSC('/state', [json.dumps(st)])


def onFrameStart(frame):
    S['frames'] += 1
    try:
        _step()
        _show()
        _push_state()
    except Exception:  # noqa: BLE001
        S['err'] = traceback.format_exc()[-600:]
    _status()
    return
