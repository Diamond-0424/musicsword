package tw.musicsword.phonetest;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.util.ArrayDeque;
import java.util.Locale;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * 手機＝劍柄。跟 ESP32 一樣：感測器 OSC 送到電腦 :9000，在 :9001 收 /led/* 燈光指令。
 * 另外可以「直連 Surge」：手機自己判斷動作，把 MIDI 包成 OSC /midi 送到電腦上的 midi_bridge.py（:9002）。
 */
public class MainActivity extends Activity implements SensorEventListener, SwordEngine.Ui {

    static final int OSC_PORT = 9000, LED_PORT = 9001, BRIDGE_PORT = 9002;
    private static final float G = 9.80665f;

    private final Handler main = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private SwordEngine engine;

    // 網路
    private DatagramSocket sendSock, recvSock;
    private volatile InetAddress host;
    private final ConcurrentLinkedQueue<Object[]> outQ = new ConcurrentLinkedQueue<>();
    private volatile int sentCount, sentPerSec;
    private volatile long lastPong = -10_000, lastTdLed = -10_000;
    private volatile String bridgeMidiName = "";
    private ScheduledExecutorService ticker;
    private Thread recvThread, autoThread;

    // 感測器
    private SensorManager sm;
    private HandlerThread sensorThread;
    private boolean sensing, haveLinear, haveGameRv;
    private final float[] rot = new float[9], grav = {0, 0, 1};
    private final float[] gyro = new float[3], acc = {0, 0, 1}, lin = new float[3];
    private float elev, roll;

    // 畫面
    private LedView led;
    private TextView tvStatus, tvRead, tvLog, tvStep, tvPitch;
    private Button btnSensor, btnAuto;
    private final ArrayDeque<String> logLines = new ArrayDeque<>();
    private Vibrator vibrator;

    // =====================================================================

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        prefs = getSharedPreferences("musicsword", MODE_PRIVATE);
        vibrator = getSystemService(Vibrator.class);
        sm = getSystemService(SensorManager.class);

        engine = new SwordEngine((pkt, toBridge) -> outQ.add(new Object[]{pkt, toBridge ? BRIDGE_PORT : OSC_PORT}), this);
        for (int i = 0; i < engine.cfg.length; i++) engine.cfg[i] = prefs.getFloat("p" + i, SwordEngine.P_DEFAULT[i]);
        engine.sendOsc = prefs.getBoolean("osc", true);
        engine.sendMidi = prefs.getBoolean("midi", false);

        setContentView(buildUi());
        setHost(prefs.getString("ip", "192.168.137.1"));
    }

    @Override
    protected void onStart() {
        // 用 onStart／onStop 而不是 onResume／onPause：拉下控制中心、跳出對話框時 App 仍在畫面上，要繼續送
        super.onStart();
        startNetwork();
        if (sensing) registerSensors();
        // 除錯用：adb shell am start -n tw.musicsword.phonetest/.MainActivity --ez autotest true
        maybeAutoTest(getIntent());
    }

    @Override
    protected void onNewIntent(android.content.Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        maybeAutoTest(intent);
    }

    private void maybeAutoTest(android.content.Intent intent) {
        if (intent.getBooleanExtra("autotest", false)) {
            intent.removeExtra("autotest");
            main.postDelayed(() -> { if (autoThread == null || !autoThread.isAlive()) toggleAuto(); }, 500);
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        engine.abortAutoTest();
        engine.panic();
        unregisterSensors();
        stopNetwork(); // 會先把 panic 的 All Notes Off 送出去
    }

    // =====================================================================
    // 網路
    // =====================================================================

    private void startNetwork() {
        try {
            sendSock = new DatagramSocket();
        } catch (Exception e) {
            log("無法建立 UDP：" + e.getMessage());
            return;
        }
        recvThread = new Thread(this::receiveLoop, "osc-in");
        recvThread.start();

        ticker = Executors.newSingleThreadScheduledExecutor();
        ticker.scheduleAtFixedRate(() -> {
            try { engine.tick(); flush(); } catch (Throwable t) { log("tick 錯誤：" + t); }
        }, 0, 10, TimeUnit.MILLISECONDS);
        ticker.scheduleAtFixedRate(() -> {
            if (engine.sendMidi) outQ.add(new Object[]{Osc.msg("/ping"), BRIDGE_PORT});
            sentPerSec = sentCount; sentCount = 0;
            main.post(this::updateStatus);
        }, 0, 1, TimeUnit.SECONDS);
        ticker.scheduleAtFixedRate(() -> main.post(this::updateReadout), 0, 60, TimeUnit.MILLISECONDS);
    }

    private void stopNetwork() {
        if (ticker != null) {
            ticker.shutdownNow();
            try { ticker.awaitTermination(200, TimeUnit.MILLISECONDS); } catch (InterruptedException ignored) { }
            ticker = null;
        }
        Thread flusher = new Thread(this::flush); // 最後一批（例如 All Notes Off）
        flusher.start();
        try { flusher.join(300); } catch (InterruptedException ignored) { }
        if (recvSock != null) recvSock.close();
        if (sendSock != null) sendSock.close();
    }

    private void flush() {
        InetAddress h = host;
        Object[] item;
        while ((item = outQ.poll()) != null) {
            if (h == null || sendSock == null) continue;
            byte[] p = (byte[]) item[0];
            try {
                sendSock.send(new DatagramPacket(p, p.length, h, (Integer) item[1]));
                sentCount++;
            } catch (Exception ignored) {
                // 網路暫時不通：丟掉，下一包 10 ms 後就來
            }
        }
    }

    private void receiveLoop() {
        try {
            recvSock = new DatagramSocket(null);
            recvSock.setReuseAddress(true);
            recvSock.bind(new InetSocketAddress(LED_PORT));
            byte[] buf = new byte[2048];
            while (!recvSock.isClosed()) {
                DatagramPacket p = new DatagramPacket(buf, buf.length);
                recvSock.receive(p);
                for (Osc.Message m : Osc.parse(p.getData(), p.getOffset(), p.getLength())) onOsc(m);
            }
        } catch (Exception e) {
            if (recvSock != null && !recvSock.isClosed()) log("收不到 :" + LED_PORT + "：" + e.getMessage());
        }
    }

    private void onOsc(Osc.Message m) {
        int kind;
        switch (m.address) {
            case "/pong":
                lastPong = SwordEngine.now();
                bridgeMidiName = m.args.length > 0 ? String.valueOf(m.args[0]) : "";
                return;
            case "/led/flash": kind = SwordEngine.LED_FLASH; break;
            case "/led/hue": kind = SwordEngine.LED_HUE; break;
            case "/led/level": kind = SwordEngine.LED_LEVEL; break;
            case "/led/thrust": kind = SwordEngine.LED_THRUST; break;
            default: return;
        }
        lastTdLed = SwordEngine.now();
        led.command(kind, m.floatArg(0, 1f));
    }

    private void setHost(String ip) {
        new Thread(() -> {
            try {
                host = InetAddress.getByName(ip.trim());
            } catch (Exception e) {
                host = null;
            }
            main.post(this::updateStatus);
        }).start();
    }

    // =====================================================================
    // 感測器
    // =====================================================================

    private void registerSensors() {
        if (sensorThread == null) { sensorThread = new HandlerThread("sensors"); sensorThread.start(); }
        Handler h = new Handler(sensorThread.getLooper());
        int us = 5000; // 200 Hz（Android 12 以上不需額外權限的上限）
        Sensor rv = sm.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR);
        Sensor gy = sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE);
        Sensor ac = sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        Sensor la = sm.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION);
        haveGameRv = rv != null && sm.registerListener(this, rv, us, h);
        boolean g = gy != null && sm.registerListener(this, gy, us, h);
        boolean a = ac != null && sm.registerListener(this, ac, us, h);
        haveLinear = la != null && sm.registerListener(this, la, us, h);
        log(String.format(Locale.ROOT, "感測器：旋轉向量%s　陀螺儀%s　加速度%s　線性加速度%s",
                ok(haveGameRv), ok(g), ok(a), haveLinear ? "✓" : "✗（改用濾波）"));
        if (!g) log("⚠ 沒有陀螺儀：「揮」偵測不到，只能用手動按鈕測");
        engine.setRealOn(true);
    }

    private static String ok(boolean b) { return b ? "✓" : "✗"; }

    private void unregisterSensors() {
        sm.unregisterListener(this);
        engine.setRealOn(false);
    }

    /** 手機座標 (x 右, y 上, z 出螢幕) → 劍柄座標 (x＝劍身/手機頂端, y, z)，維持右手系。 */
    private static void toSword(float[] p, float scale, float[] out) {
        out[0] = p[1] * scale;
        out[1] = p[0] * scale;
        out[2] = -p[2] * scale;
    }

    @Override
    public void onSensorChanged(SensorEvent e) {
        switch (e.sensor.getType()) {
            case Sensor.TYPE_GAME_ROTATION_VECTOR:
                SensorManager.getRotationMatrixFromVector(rot, e.values);
                // rot[7]＝手機 y 軸（劍尖）在世界座標的「上」分量
                elev = (float) Math.toDegrees(Math.asin(Math.max(-1, Math.min(1, rot[7]))));
                roll = (float) Math.toDegrees(Math.atan2(rot[6], rot[8]));
                break;
            case Sensor.TYPE_GYROSCOPE:
                toSword(e.values, 1f, gyro);
                break;
            case Sensor.TYPE_ACCELEROMETER:
                toSword(e.values, 1f / G, acc);
                for (int i = 0; i < 3; i++) grav[i] += (acc[i] - grav[i]) * 0.1f;
                if (!haveLinear) for (int i = 0; i < 3; i++) lin[i] = acc[i] - grav[i];
                if (!haveGameRv) elev = (float) Math.toDegrees(Math.asin(Math.max(-1, Math.min(1, grav[0]))));
                break;
            case Sensor.TYPE_LINEAR_ACCELERATION:
                toSword(e.values, 1f / G, lin);
                break;
            default:
                return;
        }
        engine.setReal(elev, roll, gyro, acc, lin);
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) { }

    // =====================================================================
    // SwordEngine.Ui（可能從任何執行緒呼叫）
    // =====================================================================

    @Override
    public void log(String line) {
        android.util.Log.i("Musicsword", line);
        main.post(() -> {
            logLines.addFirst(line);
            while (logLines.size() > 16) logLines.removeLast();
            if (tvLog != null) tvLog.setText(String.join("\n", logLines));
        });
    }

    @Override
    public void led(int kind, float value) {
        // TouchDesigner 有在回傳燈光時，以它為準（測的就是那條路）
        if (SwordEngine.now() - lastTdLed > 1000) led.command(kind, value);
    }

    @Override
    public void vibrate(int ms, int amplitude) {
        if (vibrator == null || !vibrator.hasVibrator()) return;
        int amp = vibrator.hasAmplitudeControl() ? amplitude : VibrationEffect.DEFAULT_AMPLITUDE;
        vibrator.vibrate(VibrationEffect.createOneShot(ms, amp));
    }

    @Override
    public void step(String text) {
        android.util.Log.i("Musicsword", "【巡檢】" + text);
        main.post(() -> tvStep.setText(text));
    }

    // =====================================================================
    // 畫面
    // =====================================================================

    private void updateStatus() {
        if (tvStatus == null) return;
        long now = SwordEngine.now();
        String bridge = !engine.sendMidi ? "未使用"
                : now - lastPong < 2500 ? "已連上 ✓ " + bridgeMidiName : "沒回應 ✗";
        String ledSrc = now - lastTdLed < 1500 ? "TouchDesigner 回傳 ✓" : "手機本機判斷";
        tvStatus.setText(String.format(Locale.ROOT,
                "電腦 %s　送出 %d 包/秒\n直連橋接（:%d）：%s\n燈光來源：%s",
                host == null ? "（IP 無效）" : host.getHostAddress(), sentPerSec, BRIDGE_PORT, bridge, ledSrc));
    }

    private void updateReadout() {
        SwordEngine e = engine;
        tvRead.setText(String.format(Locale.ROOT,
                "仰角 %6.1f°　側傾 %6.1f°%s\n音　 %-4s（第 %d 格）　%s\n揮速 %5.2f rad/s　CC11 %3d\n加速 %5.2f g\n動作 %s",
                e.outElev, e.outRoll, e.outVirtual ? "　〔虛擬〕" : "",
                SwordEngine.name(e.outNote), e.outIdx, e.outSet,
                e.outSpeed, e.outCC, e.outLin, e.outAction));
    }

    private int dp(float v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics()));
    }

    private View buildUi() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF121212);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(14);
        col.setPadding(pad, pad, pad, pad);
        scroll.addView(col);
        scroll.setOnApplyWindowInsetsListener((v, ins) -> {
            int top, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets s = ins.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                top = s.top; bottom = s.bottom;
            } else {
                top = ins.getSystemWindowInsetTop(); bottom = ins.getSystemWindowInsetBottom();
            }
            v.setPadding(0, top, 0, bottom);
            return ins;
        });

        TextView title = text("Musicsword 測試劍柄", 22, Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        col.addView(title);
        col.addView(text("直拿手機，手機頂端＝劍尖。螢幕朝自己時，往前就是劈／刺的方向。", 13, 0xFF9E9E9E));

        tvStatus = text("", 13, 0xFFB0BEC5);
        tvStatus.setPadding(0, dp(8), 0, 0);
        col.addView(tvStatus);

        led = new LedView(this);
        col.addView(led, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(150)));

        tvRead = text("", 14, 0xFFE0E0E0);
        tvRead.setTypeface(Typeface.MONOSPACE);
        col.addView(tvRead);

        btnSensor = button("開始感測（手機當劍柄）", 0xFF1565C0);
        btnSensor.setOnClickListener(v -> {
            sensing = !sensing;
            if (sensing) registerSensors(); else unregisterSensors();
            btnSensor.setText(sensing ? "停止感測（改用下方手動按鈕）" : "開始感測（手機當劍柄）");
        });
        col.addView(btnSensor, fullWidth(dp(60)));

        Button hilt = button("劍柄按鈕\n短按：換一組音　長按：全部重來", 0xFF4E342E);
        hilt.setOnTouchListener((v, ev) -> {
            if (ev.getActionMasked() == MotionEvent.ACTION_DOWN) { engine.press(); v.setPressed(true); }
            else if (ev.getActionMasked() == MotionEvent.ACTION_UP || ev.getActionMasked() == MotionEvent.ACTION_CANCEL) {
                engine.release(); v.setPressed(false);
            }
            return true;
        });
        col.addView(hilt, fullWidth(dp(84)));

        // ---- 手動測試 ----
        col.addView(header("手動測試（不用揮也能測每個聲音）"));
        tvPitch = text("", 14, 0xFFE0E0E0);
        col.addView(tvPitch);
        SeekBar pitch = new SeekBar(this);
        pitch.setMax(10);
        pitch.setProgress(5);
        pitch.setOnSeekBarChangeListener(new SeekBarAdapter(p -> {
            engine.setVirtualIdx(p);
            tvPitch.setText(String.format(Locale.ROOT, "虛擬仰角：第 %d 格 → %s（開著感測時以真實仰角為準）",
                    p, SwordEngine.name(engine.noteOf(p))));
        }));
        tvPitch.setText("虛擬仰角：第 5 格（開著感測時以真實仰角為準）");
        col.addView(pitch);

        col.addView(row(
                tap("輕劈", () -> engine.virtualStrike(1.9f)),
                tap("中劈", () -> engine.virtualStrike(3.9f)),
                tap("重劈", () -> engine.virtualStrike(6f))));
        col.addView(row(
                hold("慢揮（按住）", 3f),
                hold("快揮（按住）", 7f),
                tap("刺", engine::virtualThrust)));
        Button panic = button("全部靜音（All Notes Off）", 0xFFB71C1C);
        panic.setOnClickListener(v -> engine.panic());
        col.addView(panic, fullWidth(dp(52)));

        // ---- 自動巡檢 ----
        col.addView(header("自動巡檢"));
        btnAuto = button("▶ 依序測試全部聲音動作（約 25 秒）", 0xFF2E7D32);
        btnAuto.setOnClickListener(v -> toggleAuto());
        col.addView(btnAuto, fullWidth(dp(56)));
        tvStep = text("音階 → 力道 → 揮 → 邊揮邊換音 → 停 → 刺 → 按鈕", 14, 0xFFA5D6A7);
        col.addView(tvStep);

        // ---- 連線設定 ----
        col.addView(header("連線"));
        col.addView(text("電腦 IP（筆電開熱點時通常是 192.168.137.1）", 13, 0xFF9E9E9E));
        EditText ip = new EditText(this);
        ip.setText(prefs.getString("ip", "192.168.137.1"));
        ip.setTextColor(Color.WHITE);
        ip.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        ip.setSingleLine(true);
        ip.addTextChangedListener(new TextWatcher() {
            public void beforeTextChanged(CharSequence s, int a, int b, int c) { }
            public void onTextChanged(CharSequence s, int a, int b, int c) { }
            public void afterTextChanged(Editable s) {
                prefs.edit().putString("ip", s.toString()).apply();
                setHost(s.toString());
            }
        });
        col.addView(ip);

        CheckBox cbOsc = check("感測器 OSC → TouchDesigner（:" + OSC_PORT + "，跟 ESP32 一樣）", engine.sendOsc);
        cbOsc.setOnCheckedChangeListener((v, on) -> { engine.sendOsc = on; prefs.edit().putBoolean("osc", on).apply(); });
        col.addView(cbOsc);
        CheckBox cbMidi = check("直連 Surge XT：手機判斷 → midi_bridge.py（:" + BRIDGE_PORT + "）→ loopMIDI", engine.sendMidi);
        cbMidi.setOnCheckedChangeListener((v, on) -> {
            if (!on) engine.panic();
            engine.sendMidi = on;
            prefs.edit().putBoolean("midi", on).apply();
            updateStatus();
        });
        col.addView(cbMidi);
        col.addView(text("TouchDesigner 已經會送 MIDI 時，不要同時勾「直連」，否則會彈兩次。\n"
                + "燈光：TouchDesigner 的 oscout_led 改指向這支手機的 IP、Port " + LED_PORT + "。", 12, 0xFF9E9E9E));

        // ---- 門檻 ----
        col.addView(header("判斷門檻（看上面的讀數來調）"));
        SeekBar[] bars = new SeekBar[engine.cfg.length];
        TextView[] labels = new TextView[engine.cfg.length];
        for (int i = 0; i < engine.cfg.length; i++) {
            final int k = i;
            labels[k] = text("", 13, 0xFFE0E0E0);
            bars[k] = new SeekBar(this);
            bars[k].setMax(1000);
            bars[k].setProgress(toBar(k, engine.cfg[k]));
            labels[k].setText(paramLabel(k));
            bars[k].setOnSeekBarChangeListener(new SeekBarAdapter(p -> {
                engine.cfg[k] = SwordEngine.P_MIN[k] + (SwordEngine.P_MAX[k] - SwordEngine.P_MIN[k]) * p / 1000f;
                labels[k].setText(paramLabel(k));
                prefs.edit().putFloat("p" + k, engine.cfg[k]).apply();
            }));
            col.addView(labels[k]);
            col.addView(bars[k]);
        }
        Button reset = button("門檻恢復預設", 0xFF424242);
        reset.setOnClickListener(v -> {
            for (int k = 0; k < bars.length; k++) bars[k].setProgress(toBar(k, SwordEngine.P_DEFAULT[k]));
        });
        col.addView(reset, fullWidth(dp(48)));

        // ---- 紀錄 ----
        col.addView(header("事件紀錄"));
        tvLog = text("", 12, 0xFFBDBDBD);
        tvLog.setTypeface(Typeface.MONOSPACE);
        col.addView(tvLog);

        updateStatus();
        return scroll;
    }

    private void toggleAuto() {
        if (autoThread != null && autoThread.isAlive()) {
            engine.abortAutoTest();
            return;
        }
        autoThread = new Thread(() -> {
            engine.runAutoTest();
            main.post(() -> btnAuto.setText("▶ 依序測試全部聲音動作（約 25 秒）"));
        }, "auto-test");
        btnAuto.setText("■ 中止巡檢");
        autoThread.start();
    }

    private String paramLabel(int k) {
        return String.format(Locale.ROOT, "%s：%.2f", SwordEngine.P_LABEL[k], engine.cfg[k]);
    }

    private static int toBar(int k, float v) {
        return Math.round((v - SwordEngine.P_MIN[k]) / (SwordEngine.P_MAX[k] - SwordEngine.P_MIN[k]) * 1000f);
    }

    // ---- 小元件 ----

    private TextView text(String s, float sp, int color) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    private TextView header(String s) {
        TextView t = text(s, 16, Color.WHITE);
        t.setTypeface(Typeface.DEFAULT_BOLD);
        t.setPadding(0, dp(20), 0, dp(6));
        return t;
    }

    private Button button(String s, int bg) {
        Button b = new Button(this);
        b.setText(s);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(15);
        b.setBackgroundTintList(android.content.res.ColorStateList.valueOf(bg));
        b.setGravity(Gravity.CENTER);
        return b;
    }

    private Button tap(String s, Runnable r) {
        Button b = button(s, 0xFF37474F);
        b.setOnClickListener(v -> r.run());
        return b;
    }

    private Button hold(String s, float radPerSec) {
        Button b = button(s, 0xFF37474F);
        b.setOnTouchListener((v, ev) -> {
            int a = ev.getActionMasked();
            if (a == MotionEvent.ACTION_DOWN) { engine.setSwing(radPerSec); v.setPressed(true); }
            else if (a == MotionEvent.ACTION_UP || a == MotionEvent.ACTION_CANCEL) { engine.setSwing(0); v.setPressed(false); }
            return true;
        });
        return b;
    }

    private CheckBox check(String s, boolean on) {
        CheckBox c = new CheckBox(this);
        c.setText(s);
        c.setTextColor(0xFFE0E0E0);
        c.setChecked(on);
        return c;
    }

    private LinearLayout row(View... views) {
        LinearLayout r = new LinearLayout(this);
        r.setOrientation(LinearLayout.HORIZONTAL);
        for (View v : views) {
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, dp(64), 1f);
            lp.setMargins(dp(2), dp(2), dp(2), dp(2));
            r.addView(v, lp);
        }
        return r;
    }

    private LinearLayout.LayoutParams fullWidth(int h) {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, h);
        lp.setMargins(0, dp(4), 0, dp(4));
        return lp;
    }

    private static final class SeekBarAdapter implements SeekBar.OnSeekBarChangeListener {
        interface OnChange { void onChange(int progress); }
        private final OnChange f;
        SeekBarAdapter(OnChange f) { this.f = f; }
        @Override public void onProgressChanged(SeekBar s, int p, boolean fromUser) { f.onChange(p); }
        @Override public void onStartTrackingTouch(SeekBar s) { }
        @Override public void onStopTrackingTouch(SeekBar s) { }
    }
}
