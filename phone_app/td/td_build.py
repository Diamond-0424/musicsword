# Musicsword 手機測試 — TouchDesigner 網路建置
# 由 /project1/bootstrap（Execute DAT，Start／Create 時）執行。可以重複執行：已存在的節點只會更新設定。
# 結果寫到同資料夾的 td_status.txt。
import os

PHONE_IP = '192.168.137.245'   # 手機在熱點裡的 IP（App 不用改；這裡是燈光回傳的目的地）
BRIDGE_IP = '127.0.0.1'        # midi_bridge.py 在同一台電腦

_here = project.folder
_root = op('/project1')
_log = []


def _setpar(o, names, value):
    for n in names:
        p = getattr(o.par, n, None)
        if p is not None:
            p.val = value
            _log.append('{}.{} = {}'.format(o.name, n, value))
            return
    _log.append('!! {}：找不到參數 {}；現有：{}'.format(o.name, names, [p.name for p in o.pars()][:80]))


def _node(optype, name, x, y):
    o = _root.op(name)
    if o is None:
        o = _root.create(optype, name)
        _log.append('建立 ' + o.path)
    o.nodeX, o.nodeY = x, y
    return o


# 舊版用 OSC In CHOP 收；它跟 OSC In DAT 會搶同一個 port，所以有的話先刪掉
if _root.op('oscin1') is not None:
    _root.op('oscin1').destroy()
    _log.append('刪除舊的 oscin1')

# 判斷邏輯放在 Text DAT，和 td_logic.py 同步（存檔就重新載入）
src = _node(textDAT, 'logic_src', 400, 380)
_setpar(src, ['file'], os.path.join(_here, 'td_logic.py'))
_setpar(src, ['syncfile'], True)

# 收劍柄（手機）的 OSC：每一則都交給 logic_src 的 onReceiveOSC
oscin = _node(oscinDAT, 'oscin_dat', 0, 200)
_setpar(oscin, ['port'], 9000)
_setpar(oscin, ['callbacks'], 'logic_src')
_setpar(oscin, ['maxlines'], 20)
_setpar(oscin, ['clamp'], True)

# 給人看的曲線：logic 每格把數值寫進 sword_vals，trail1 畫最近 5 秒
vals = _node(constantCHOP, 'sword_vals', 0, 380)
_names = ['pitch', 'roll', 'gyro_x', 'gyro_y', 'gyro_z', 'acc_x', 'acc_y', 'acc_z', 'swing_speed', 'cc11']
try:
    vals.seq.const.numBlocks = len(_names)
except Exception as e:  # noqa: BLE001  舊版 Constant CHOP 沒有 sequence
    _log.append('（Constant CHOP 無 seq：{}）'.format(e))
for _i, _n in enumerate(_names):
    _setpar(vals, ['const{}name'.format(_i)], _n)

trail = _node(trailCHOP, 'trail1', 200, 380)
trail.inputConnectors[0].connect(vals)
trail.viewer = True
_setpar(trail, ['wlength'], 5)
_setpar(trail, ['wlengthunit'], 's')

led = _node(oscoutDAT, 'oscout_led', 0, -50)
_setpar(led, ['address', 'netaddress'], PHONE_IP)
_setpar(led, ['port'], 9001)

bridge = _node(oscoutDAT, 'oscout_bridge', 200, -50)
_setpar(bridge, ['address', 'netaddress'], BRIDGE_IP)
_setpar(bridge, ['port'], 9002)

_node(midioutCHOP, 'midiout1', 400, -50)

logic = _node(executeDAT, 'logic', 400, 200)
logic.text = (
    "# 每一格把工作交給 logic_src（= td_logic.py）\n"
    "def onFrameStart(frame):\n"
    "    op('logic_src').module.onFrameStart(frame)\n"
    "    return\n"
)
_setpar(logic, ['framestart'], True)
_setpar(logic, ['active'], True)

try:
    project.cookRate = 120   # td_surge_guide 第 6 節：120 fps，最壞只等 8.3 ms
    _log.append('cookRate = 120')
except Exception as e:  # noqa: BLE001
    _log.append('!! cookRate：{}'.format(e))

with open(os.path.join(_here, 'td_status.txt'), 'w', encoding='utf-8') as f:
    f.write('BUILD OK\n' + '\n'.join(_log) + '\n')
