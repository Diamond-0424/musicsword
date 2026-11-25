package tw.musicsword.phonetest;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.os.SystemClock;
import android.view.View;

/**
 * 模擬護手上的 8 顆 WS2812，吃跟劍柄一樣的四種指令（td_surge_guide 第 5 節）：
 * flash（劈的閃光，自己衰減）、hue（音高→顏色）、level（揮速→持續亮度）、thrust（流光繞一圈）。
 */
final class LedView extends View {
    private static final int N = 8;
    private static final long FLASH_MS = 320, THRUST_MS = 450;

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint ring = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final float[] hsv = {0, 0.85f, 1};

    private volatile float hue = 0, level = 0, flash = 0;
    private volatile long flashAt = -10_000, thrustAt = -10_000;

    LedView(Context c) {
        super(c);
        ring.setStyle(Paint.Style.STROKE);
        ring.setColor(0xFF3A3A3A);
        ring.setStrokeWidth(3 * getResources().getDisplayMetrics().density);
    }

    void command(int kind, float v) {
        switch (kind) {
            case SwordEngine.LED_FLASH: flash = v; flashAt = SystemClock.uptimeMillis(); break;
            case SwordEngine.LED_HUE: hue = Math.max(0, Math.min(1, v)); break;
            case SwordEngine.LED_LEVEL: level = Math.max(0, Math.min(1, v)); break;
            case SwordEngine.LED_THRUST: thrustAt = SystemClock.uptimeMillis(); break;
            default: break;
        }
    }

    @Override
    protected void onDraw(Canvas c) {
        long now = SystemClock.uptimeMillis();
        float w = getWidth(), h = getHeight();
        float cx = w / 2, cy = h / 2;
        float r = Math.min(w, h) * 0.36f;
        float dot = Math.min(w, h) * 0.075f;

        c.drawCircle(cx, cy, r, ring);

        float tf = (now - flashAt) / (float) FLASH_MS;
        float flashNow = tf < 1 ? flash * (1 - tf) * (1 - tf) : 0;
        float base = Math.max(level, flashNow);
        float tt = (now - thrustAt) / (float) THRUST_MS;

        hsv[0] = hue * 270f; // 0＝紅 … 1＝藍紫
        int color = Color.HSVToColor(hsv);
        for (int i = 0; i < N; i++) {
            double ang = -Math.PI / 2 + i * 2 * Math.PI / N;
            float x = cx + (float) (r * Math.cos(ang)), y = cy + (float) (r * Math.sin(ang));
            float b = base;
            if (tt >= 0 && tt < 1) { // 流光：一顆亮點繞一圈
                float pos = tt * N;
                float d = Math.abs(i - pos);
                b = Math.max(b, Math.max(0, 1 - d / 1.5f));
            }
            b = 0.07f + 0.93f * b;
            paint.setColor(color);
            paint.setAlpha(Math.round(b * 255));
            c.drawCircle(x, y, dot * (0.8f + 0.4f * b), paint);
        }
        postInvalidateOnAnimation();
    }
}
