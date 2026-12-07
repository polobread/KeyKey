package tw.chichi77.keykey.android;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.os.Handler;
import android.os.Looper;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import java.util.List;

/** Independent drawing, labels, hit-testing and repeat lifecycle for the new numeric page. */
final class NumericKeypadView extends View {
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final BackspaceRepeater repeater = new BackspaceRepeater(new Handler(Looper.getMainLooper()));
    private final Handler handler = new Handler(Looper.getMainLooper());
    private BopomofoKeyboardView.Listener listener;
    private boolean computer = true, integrated, pickerOpened;
    private InputFieldPolicy policy = InputFieldPolicy.DEFAULT;
    private NumericKeypad.Key pressed;
    private final Runnable picker = () -> { pickerOpened = true; if (listener != null) listener.onInputMethodPicker(); };
    NumericKeypadView(Context context) { super(context); setBackgroundColor(Color.rgb(218, 223, 232)); }
    void setListener(BopomofoKeyboardView.Listener listener) { this.listener = listener; }
    void configure(boolean computer, boolean integrated, InputFieldPolicy policy) {
        if (this.computer != computer || this.integrated != integrated || this.policy != policy) cancelPress();
        this.computer = computer; this.integrated = integrated; this.policy = policy; invalidate();
    }
    List<NumericKeypad.Key> keys() { return NumericKeypad.keys(getWidth()-dp(6), getHeight()-dp(6), dp(3), computer, integrated); }
    private float dp(float value) { return value * getResources().getDisplayMetrics().density; }
    private RectF bounds(NumericKeypad.Key key) { return new RectF(dp(3)+key.left(), dp(3)+key.top(), dp(3)+key.right(), dp(3)+key.bottom()); }
    @Override protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        for (var key : keys()) {
            String action = key.action();
            RectF rect = bounds(key);
            boolean control = List.of("BACKSPACE","SPACE","SYMBOL","SETTINGS","GLOBE","MODE","DISMISS").contains(action);
            boolean enabled = policy.isKeyEnabled(action, InputEngine.InputMode.NUMBER, false);
            paint.setColor(action.equals("ENTER") ? Color.rgb(48,93,152) : control ? Color.rgb(198,207,222) : Color.WHITE);
            paint.setAlpha(enabled ? 255 : 92);
            canvas.drawRoundRect(rect, dp(5), dp(5), paint);
            String caption = switch(action) {
                case "BACKSPACE" -> "刪除"; case "SPACE" -> "空白"; case "SYMBOL" -> "符";
                case "SETTINGS" -> "設"; case "GLOBE" -> "🌐"; case "MODE" -> "ㄅ/英";
                case "DISMISS" -> "▼"; case "ENTER" -> policy.enterLabel().isEmpty() ? "↵" : policy.enterLabel();
                default -> action;
            };
            paint.setColor(action.equals("ENTER") ? Color.WHITE : Color.rgb(24,31,44));
            paint.setAlpha(enabled ? 255 : 92);
            paint.setTextSize(Math.min(dp(action.length()==1 ? 32 : 18), rect.height()*.45f));
            float textWidth = paint.measureText(caption);
            if (textWidth > rect.width()-dp(6)) paint.setTextSize(paint.getTextSize()*(rect.width()-dp(6))/textWidth);
            paint.setTextAlign(Paint.Align.CENTER);
            var fm = paint.getFontMetrics();
            canvas.drawText(caption,rect.centerX(),rect.centerY()-(fm.ascent+fm.descent)/2,paint);
        }
    }
    private NumericKeypad.Key hit(float x,float y) {
        return keys().stream().filter(k -> bounds(k).contains(x,y) && policy.isKeyEnabled(k.action(),InputEngine.InputMode.NUMBER,false)).findFirst().orElse(null);
    }
    @Override public boolean onTouchEvent(MotionEvent event) {
        switch(event.getActionMasked()) {
            case MotionEvent.ACTION_DOWN -> {
                cancelPress(); pressed=hit(event.getX(),event.getY());
                if (pressed == null) return true;
                if(listener != null) listener.onPress();
                if(pressed.action().equals("BACKSPACE")) { emit("BACKSPACE"); repeater.start(() -> emit("BACKSPACE")); }
                if(pressed.action().equals("GLOBE") || pressed.action().equals("SETTINGS")) handler.postDelayed(picker, ViewConfiguration.getLongPressTimeout());
            }
            case MotionEvent.ACTION_MOVE -> { if (pressed != null && !bounds(pressed).contains(event.getX(),event.getY())) cancelPress(); }
            case MotionEvent.ACTION_UP -> {
                var key=pressed;
                boolean fire=key!=null && !pickerOpened && !key.action().equals("BACKSPACE") && bounds(key).contains(event.getX(),event.getY());
                cancelPress(); if(fire) { emit(key.action()); performClick(); }
            }
            case MotionEvent.ACTION_CANCEL -> cancelPress();
        }
        return true;
    }
    private void emit(String key) { if(listener != null) listener.onKey(key); }
    void cancelPress() { repeater.stop(); handler.removeCallbacks(picker); pressed=null; pickerOpened=false; }
    @Override protected void onDetachedFromWindow() { cancelPress(); super.onDetachedFromWindow(); }
    @Override public boolean performClick() { super.performClick(); return true; }
}
