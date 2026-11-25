package tw.musicsword.phonetest;

import android.os.SystemClock;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.Locale;

/**
 * 把「劍柄姿態」翻成音樂動作，規則照 td_surge_guide.html：
 * <ul>
 *   <li>仰角 → 五聲音階音高（劍尖越高音越高）</li>
 *   <li>劈（加速度突變）→ ch1 Note On／Off，力道＝加速度峰值</li>
 *   <li>揮（角速度）→ ch2 Note On ＋ CC11／CC1 持續送</li>
 *   <li>刺（沿劍身往前衝）→ ch1／ch2 Pitch Bend 往上滑</li>
 *   <li>停（幾乎不轉）→ CC11 淡到 0，再 Note Off ch2</li>
 *   <li>按鈕：短按換音組、長按全部重來</li>
 * </ul>
 * 每 10 ms 呼叫一次 {@link #tick()}。座標一律用「劍柄座標」：x＝劍身方向（劍尖），單位 g、rad/s、度。
 *
 * <p>手動按鈕與自動巡檢不直接送 MIDI，而是製造「虛擬感測器訊號」（加速度尖峰、角速度），
 * 讓它們跟真的揮手機走同一條判斷路線；送給 TouchDesigner 的 OSC 也會帶著這些虛擬訊號。
 */
final class SwordEngine {

    interface Sink {
        /** toBridge=true 送到 midi_bridge（:9002），否則送到 TouchDesigner（:9000）。 */
        void send(byte[] packet, boolean toBridge);
    }

    interface Ui {
        void log(String line);
        void led(int kind, float value);
        void vibrate(int ms, int amplitude);
        void step(String text);
    }

    static final int LED_FLASH = 0, LED_HUE = 1, LED_LEVEL = 2, LED_THRUST = 3;

    // ---- 可調參數（設定頁的拉桿直接改這個陣列）----
    static final int P_STRIKE = 0, P_THRUST = 1, P_SHARE = 2, P_SWING_ON = 3, P_STILL = 4,
            P_CC_SCALE = 5, P_VEL_SCALE = 6, P_ELEV = 7;
    static final String[] P_LABEL = {
            "劈：加速度門檻 (g)", "刺：沿劍身加速度門檻 (g)", "刺：沿劍身的比例", "揮：開始門檻 (rad/s)",
            "停：靜止門檻 (rad/s)", "揮速 → CC11 倍率", "加速度 → 力道倍率", "仰角範圍 ±度"};
    static final float[] P_MIN = {0.5f, 0.5f, 0.5f, 0.5f, 0.1f, 4f, 5f, 20f};
    static final float[] P_MAX = {6f, 5f, 1f, 8f, 3f, 40f, 60f, 90f};
    static final float[] P_DEFAULT = {1.8f, 1.2f, 0.75f, 2.0f, 0.6f, 16f, 22f, 60f};
    final float[] cfg = P_DEFAULT.clone();

    volatile boolean sendOsc = true;   // 感測器 OSC → TouchDesigner
    volatile boolean sendMidi = false; // 本機判斷 → midi_bridge → Surge XT

    static final class Scale {
        final String name; final int root; final int[] steps;
        Scale(String name, int root, int[] steps) { this.name = name; this.root = root; this.steps = steps; }
    }

    static final Scale[] SETS = {
            new Scale("C 大調五聲", 60, new int[]{0, 2, 4, 7, 9}),
            new Scale("A 小調五聲", 57, new int[]{0, 3, 5, 7, 10}),
            new Scale("D 大調五聲", 62, new int[]{0, 2, 4, 7, 9}),
            new Scale("E 都節音階", 64, new int[]{0, 1, 5, 7, 8}),
    };

    private static final String[] NOTE_NAMES = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"};
    private static final int STRIKE_GATE_MS = 120, THRUST_NOTE_MS = 600, LONG_PRESS_MS = 600;

    private final Sink sink;
    private final Ui ui;

    SwordEngine(Sink sink, Ui ui) { this.sink = sink; this.ui = ui; }

    // ---- 真的感測器（感測器執行緒寫入）----
    private final float[] rGyro = new float[3], rAcc = {0, 0, 1}, rLin = new float[3];
    private float rElev, rRoll;
    private boolean realOn;

    // ---- 虛擬感測器（手動按鈕、自動巡檢）----
    private int vIdx = 5;
    private float vGyroTarget, vGyro;
    private boolean override; // 自動巡檢時忽略真的感測器
    private final ArrayList<float[]> spikes = new ArrayList<>(); // {結束時間, x, y, z}

    // ---- 判斷狀態 ----
    private int idx = 5, setIdx = 0;
    private float speed;
    private boolean bowing;
    private int bowNote = -1, lastCC = 0, fadeFrom;
    private long stillSince = -1, fadeStart = -1, refractUntil, bendStart = -1;
    private int lastBend = 8192;
    private final ArrayList<int[]> pendingOff = new ArrayList<>(); // {時間低 31 位元, status, note}
    private boolean pressed, longFired;
    private long pressStart;

    // ---- 給畫面看的讀數 ----
    volatile float outElev, outRoll, outSpeed, outLin;
    volatile int outNote = 60, outIdx = 5, outCC;
    volatile String outAction = "—", outSet = SETS[0].name;
    volatile boolean outVirtual = true;

    private volatile boolean autoAbort;

    static long now() { return SystemClock.uptimeMillis(); }

    // =====================================================================
    // 輸入
    // =====================================================================

    synchronized void setReal(float elev, float roll, float[] gyro, float[] acc, float[] lin) {
        rElev = elev; rRoll = roll;
        System.arraycopy(gyro, 0, rGyro, 0, 3);
        System.arraycopy(acc, 0, rAcc, 0, 3);
        System.arraycopy(lin, 0, rLin, 0, 3);
    }

    synchronized void setRealOn(boolean on) { realOn = on; }

    synchronized void setVirtualIdx(int i) { vIdx = Math.max(0, Math.min(10, i)); }

    synchronized void setSwing(float radPerSec) { vGyroTarget = radPerSec; }

    /** 製造一個「劈」的加速度尖峰（垂直劍身），大小 g。 */
    synchronized void virtualStrike(float g) {
        float mag = Math.max(g, cfg[P_STRIKE] * 1.05f);
        spikes.add(new float[]{now() + 30, 0, 0, mag});
    }

    /** 製造一個「刺」的加速度尖峰（沿劍身往前）。 */
    synchronized void virtualThrust() {
        float mag = Math.max(2f, cfg[P_THRUST] * 1.6f);
        spikes.add(new float[]{now() + 60, mag, 0, 0});
    }

    synchronized void press() {
        pressed = true; longFired = false; pressStart = now();
        if (sendOsc) sink.send(Osc.msg("/sword/btn", 1), false);
    }

    synchronized void release() {
        if (!pressed) return;
        pressed = false;
        if (sendOsc) sink.send(Osc.msg("/sword/btn", 0), false);
        if (!longFired) {
            setIdx = (setIdx + 1) % SETS.length;
            outSet = SETS[setIdx].name;
            action("短按：換音組 → " + SETS[setIdx].name);
        }
    }

    synchronized void panic() {
        allOff();
        ui.log("全部靜音：CC123 All Notes Off（ch1、ch2）");
    }

    // =====================================================================
    // 每 10 ms
    // =====================================================================

    synchronized void tick() {
        long now = now();
        vGyro += (vGyroTarget - vGyro) * 0.08f;

        boolean useReal = realOn && !override;
        float elev, roll;
        float[] g = new float[3], a = new float[3], l = new float[3];
        if (useReal) {
            elev = rElev; roll = rRoll;
            System.arraycopy(rGyro, 0, g, 0, 3);
            System.arraycopy(rAcc, 0, a, 0, 3);
            System.arraycopy(rLin, 0, l, 0, 3);
        } else {
            elev = idxToElev(vIdx); roll = 0;
            double e = Math.toRadians(elev);
            a[0] = (float) Math.sin(e); a[2] = (float) Math.cos(e); // 靜止時只量到重力
        }
        g[2] += vGyro; // 虛擬揮：繞劍柄 z 軸轉
        for (Iterator<float[]> it = spikes.iterator(); it.hasNext(); ) {
            float[] s = it.next();
            if (s[0] < now) { it.remove(); continue; }
            for (int i = 0; i < 3; i++) { l[i] += s[i + 1]; a[i] += s[i + 1]; }
        }

        if (sendOsc) {
            sink.send(Osc.msg("/sword/angle", elev, roll), false);
            sink.send(Osc.msg("/sword/gyro", g[0], g[1], g[2]), false);
            sink.send(Osc.msg("/sword/acc", a[0], a[1], a[2]), false);
            // 按鈕狀態每格都送：UDP 偶爾掉包，只在變化時送一次的話，掉了「放開」就會被當成長按
            sink.send(Osc.msg("/sword/btn", pressed ? 1 : 0), false);
        }

        detect(now, elev, g, l);

        for (Iterator<int[]> it = pendingOff.iterator(); it.hasNext(); ) {
            int[] p = it.next();
            if ((int) now - p[0] >= 0) { midi(p[1], p[2], 0); it.remove(); }
        }
        if (pressed && !longFired && now - pressStart >= LONG_PRESS_MS) {
            longFired = true;
            allOff();
            setIdx = 0; outSet = SETS[0].name;
            action("長按：全部重來（All Notes Off，回到 " + SETS[0].name + "）");
        }

        outElev = elev; outRoll = roll; outSpeed = speed; outLin = mag(l);
        outIdx = idx; outNote = noteOf(idx); outCC = bowing ? lastCC : 0; outVirtual = !useReal;
    }

    private void detect(long now, float elev, float[] g, float[] l) {
        float r = cfg[P_ELEV];
        float fidx = (clamp(elev, -r, r) + r) / (2 * r) * 10f;
        if (Math.abs(fidx - idx) > 0.65f) idx = Math.max(0, Math.min(10, Math.round(fidx))); // 遲滯，避免在兩音之間抖
        int note = noteOf(idx);

        speed += (mag(g) - speed) * 0.25f;
        float lm = mag(l);

        // 刺 vs 劈：沿劍身方向佔大部分、而且沒有在大幅轉動 → 刺
        if (now >= refractUntil) {
            if (l[0] > cfg[P_THRUST] && l[0] / Math.max(lm, 1e-3f) >= cfg[P_SHARE] && speed < 3f) {
                thrust(now, note);
                refractUntil = now + 300;
            } else if (lm > cfg[P_STRIKE]) {
                strike(now, note, lm);
                refractUntil = now + 250;
            }
        }

        // 揮（拉弦）
        if (!bowing) {
            if (speed > cfg[P_SWING_ON]) {
                int c = ccOf(speed);
                cc(2, 11, c); cc(2, 1, c);
                noteOn(2, note, 90);
                bowing = true; bowNote = note; lastCC = c; stillSince = -1; fadeStart = -1;
                action(String.format(Locale.ROOT, "揮：%s，CC11=%d", name(note), c));
                led(LED_HUE, hue(note)); led(LED_LEVEL, c / 127f);
            }
        } else {
            if (note != bowNote) { // 邊揮邊改仰角：先開新音再關舊音（圓滑）
                noteOn(2, note, 90); noteOff(2, bowNote);
                bowNote = note;
                led(LED_HUE, hue(note));
            }
            if (speed < cfg[P_STILL]) { if (stillSince < 0) stillSince = now; }
            else { stillSince = -1; fadeStart = -1; }
            if (fadeStart < 0 && stillSince >= 0 && now - stillSince > 250) {
                fadeStart = now; fadeFrom = lastCC;
                action("停：聲音淡出");
            }
            int c = lastCC;
            if (fadeStart >= 0) {
                float k = Math.min(1f, (now - fadeStart) / 400f);
                c = Math.round(fadeFrom * (1 - k));
                if (k >= 1f) {
                    cc(2, 11, 0); cc(2, 1, 0); noteOff(2, bowNote);
                    bowing = false; bowNote = -1; lastCC = 0; fadeStart = -1; stillSince = -1;
                    led(LED_LEVEL, 0);
                    ui.log("停：CC11 → 0，Note Off ch2");
                }
            } else {
                c = ccOf(speed);
            }
            if (bowing && c != lastCC) {
                cc(2, 11, c); cc(2, 1, c);
                lastCC = c;
                led(LED_LEVEL, c / 127f);
            }
        }

        // 刺的滑音：120 ms 滑上去、400 ms 回來
        if (bendStart >= 0) {
            long t = now - bendStart;
            float v = t < 120 ? t / 120f : t < 520 ? 1 - (t - 120) / 400f : 0;
            int b = 8192 + Math.round(v * 8191);
            if (t >= 520) { b = 8192; bendStart = -1; }
            if (Math.abs(b - lastBend) >= 64 || (b == 8192 && lastBend != 8192)) {
                bend(1, b); bend(2, b);
                lastBend = b;
            }
        }
    }

    private void strike(long now, int note, float g) {
        int vel = Math.max(1, Math.min(127, Math.round(g * cfg[P_VEL_SCALE])));
        noteOn(1, note, vel);
        pendingOff.add(new int[]{(int) (now + STRIKE_GATE_MS), 0x80, note});
        action(String.format(Locale.ROOT, "劈：%s 力道 %d（%.1f g）", name(note), vel, g));
        led(LED_HUE, hue(note)); led(LED_FLASH, vel / 127f);
        ui.vibrate(25 + vel / 4, Math.max(1, Math.min(255, vel * 2)));
    }

    private void thrust(long now, int note) {
        bendStart = now;
        if (!bowing) { // 沒有聲音在響的話，先彈一個音讓滑音聽得到
            noteOn(1, note, 100);
            pendingOff.add(new int[]{(int) (now + THRUST_NOTE_MS), 0x80, note});
        }
        action("刺：Pitch Bend 往上滑（ch1、ch2）");
        led(LED_THRUST, 1);
    }

    private void allOff() {
        for (int[] p : pendingOff) midi(p[1], p[2], 0);
        pendingOff.clear();
        if (bowNote >= 0) noteOff(2, bowNote);
        for (int ch = 1; ch <= 2; ch++) { cc(ch, 11, 0); cc(ch, 123, 0); bend(ch, 8192); }
        bowing = false; bowNote = -1; lastCC = 0; fadeStart = -1; stillSince = -1; bendStart = -1; lastBend = 8192;
        vGyroTarget = 0; vGyro = 0; speed = 0;
        led(LED_LEVEL, 0);
    }

    // =====================================================================
    // 自動巡檢：把所有聲音動作照順序跑一遍
    // =====================================================================

    void abortAutoTest() { autoAbort = true; }

    void runAutoTest() {
        autoAbort = false;
        synchronized (this) { override = true; }
        try {
            ui.step("1/7 音階：仰角由低到高，每格劈一下");
            for (int i = 0; i <= 10; i++) { setVirtualIdx(i); pause(60); virtualStrike(3.9f); pause(340); }

            ui.step("2/7 力道：輕 → 中 → 重");
            setVirtualIdx(5); pause(100);
            for (float g : new float[]{1.9f, 3.9f, 6f}) { virtualStrike(g); pause(700); }

            ui.step("3/7 揮：慢揮 → 快揮（CC11 變大）");
            setSwing(3f); pause(1800);
            setSwing(7f); pause(1800);

            ui.step("4/7 邊揮邊改仰角（換音）");
            for (int i : new int[]{3, 5, 7, 9, 10}) { setVirtualIdx(i); pause(450); }

            ui.step("5/7 停住：聲音淡出");
            setSwing(0); pause(1600);

            ui.step("6/7 刺：音往上滑");
            setVirtualIdx(5); pause(100);
            virtualThrust(); pause(1200);

            ui.step("7/7 按鈕：短按換音組並試彈，最後長按重設");
            for (int s = 1; s < SETS.length; s++) {
                press(); pause(80); release(); pause(200);
                for (int i = 0; i < 5; i++) { setVirtualIdx(i); pause(40); virtualStrike(3f); pause(200); }
                pause(300);
            }
            press(); pause(LONG_PRESS_MS + 150); release();
            ui.step("完成 ✓ 全部 7 項都跑過了");
        } catch (InterruptedException e) {
            panic();
            ui.step("已中止");
        } finally {
            setSwing(0);
            synchronized (this) { override = false; }
        }
    }

    private void pause(long ms) throws InterruptedException {
        long end = now() + ms;
        while (now() < end) {
            if (autoAbort) throw new InterruptedException();
            Thread.sleep(Math.min(20, Math.max(1, end - now())));
        }
    }

    // =====================================================================
    // 小工具
    // =====================================================================

    private void action(String s) { outAction = s; ui.log(s); }

    private void led(int kind, float v) { ui.led(kind, v); }

    private void midi(int status, int d1, int d2) {
        if (sendMidi) sink.send(Osc.msg("/midi", status, d1 & 127, d2 & 127), true);
    }

    private void noteOn(int ch, int note, int vel) { midi(0x90 | (ch - 1), note, vel); }
    private void noteOff(int ch, int note) { midi(0x80 | (ch - 1), note, 0); }
    private void cc(int ch, int num, int val) { midi(0xB0 | (ch - 1), num, val); }
    private void bend(int ch, int v14) { midi(0xE0 | (ch - 1), v14 & 127, (v14 >> 7) & 127); }

    int noteOf(int i) {
        Scale s = SETS[setIdx];
        return s.root + 12 * (i / s.steps.length) + s.steps[i % s.steps.length];
    }

    private float idxToElev(int i) { float r = cfg[P_ELEV]; return -r + i * (2 * r / 10f); }

    private int ccOf(float sp) { return Math.max(0, Math.min(127, Math.round(sp * cfg[P_CC_SCALE]))); }

    /** 兩個八度對應 0–1（0＝紅，1＝藍紫），同 td_surge_guide 的 /led/hue。 */
    private float hue(int note) { return clamp((note - SETS[setIdx].root) / 24f, 0, 1); }

    static String name(int note) { return NOTE_NAMES[note % 12] + (note / 12 - 1); }

    private static float mag(float[] v) { return (float) Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

    private static float clamp(float v, float lo, float hi) { return Math.max(lo, Math.min(hi, v)); }
}
