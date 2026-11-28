package tw.chichi77.keykey.android;

import android.content.Context;
import android.os.Build;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.FrameLayout;

/** Keeps a touch keyboard aligned to the bottom of its window. */
class KeyboardInputView extends FrameLayout {
    final BopomofoKeyboardView keyboard;
    private final android.widget.HorizontalScrollView readingStrip;
    private final android.widget.TextView readingLabel;
    private int readingHeight;
    private final boolean managesImeWindow;
    private final int[] locationOnScreen = new int[2];
    private int lastShortWindowHeight;
    private int lastClippedKeyboardHeight;

    KeyboardInputView(Context context, BopomofoKeyboardView keyboard) {
        this(context, keyboard, true);
    }

    KeyboardInputView(Context context, BopomofoKeyboardView keyboard, boolean managesImeWindow) {
        super(context);
        this.keyboard = keyboard;
        this.managesImeWindow = managesImeWindow;
        readingStrip = new android.widget.HorizontalScrollView(context);
        readingStrip.setFillViewport(true);
        readingStrip.setHorizontalScrollBarEnabled(false);
        readingStrip.setBackgroundColor(context.getColor(R.color.keykey_surface));
        readingLabel = new android.widget.TextView(context);
        readingLabel.setSingleLine(true);
        readingLabel.setGravity(Gravity.CENTER_VERTICAL);
        readingLabel.setTextColor(context.getColor(R.color.keykey_blue_dark));
        readingLabel.setContentDescription("組字讀音");
        readingLabel.setPadding(dp(6), 0, dp(6), 0);
        readingStrip.addView(readingLabel, new android.widget.HorizontalScrollView.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.MATCH_PARENT));
        readingStrip.setVisibility(GONE);
        addView(readingStrip, new LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, Gravity.TOP));
        addView(keyboard, new LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM));
    }

    private int dp(float value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    void setReadings(boolean enabled, java.util.List<String> readings, float fontScale) {
        int height = enabled ? dp(28 * fontScale) : 0;
        var text = new android.text.SpannableStringBuilder();
        for (int index = 0; index < readings.size(); index++) {
            if (index > 0) {
                int start = text.length(); text.append("▲");
                text.setSpan(new ReadingSeparatorSpan(), start, text.length(),
                        android.text.Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
            String reading = readings.get(index);
            text.append(reading.isEmpty() ? " " : reading);
        }
        if (!text.toString().contentEquals(readingLabel.getText())) readingLabel.setText(text);
        readingLabel.setTextSize(14 * fontScale);
        if (height == readingHeight) return;
        readingHeight = height;
        readingStrip.setVisibility(enabled ? VISIBLE : GONE);
        readingStrip.getLayoutParams().height = height;
        requestLayout();
        if (isAttachedToWindow()) post(this::requestLayout);
    }

    /** A compact upward marker below the reading baseline, without side padding. */
    private static final class ReadingSeparatorSpan extends android.text.style.MetricAffectingSpan {
        private void apply(android.text.TextPaint paint) {
            float size = paint.getTextSize();
            paint.setTextSize(size * 0.34f);
            paint.baselineShift += Math.round(size * 0.34f);
        }
        @Override public void updateDrawState(android.text.TextPaint paint) { apply(paint); }
        @Override public void updateMeasureState(android.text.TextPaint paint) { apply(paint); }
    }

    @Override public WindowInsets onApplyWindowInsets(WindowInsets insets) {
        if (managesImeWindow && Build.VERSION.SDK_INT >= 30 && !updateSystemBottomOverlap()) {
            int types = WindowInsets.Type.navigationBars();
            if (Build.VERSION.SDK_INT >= 36) types |= WindowInsets.Type.captionBar();
            keyboard.setSystemBottomInset(insets.getInsets(types).bottom);
        }
        return super.onApplyWindowInsets(insets);
    }

    @Override protected void onLayout(boolean changed, int left, int top, int right, int bottom) {
        super.onLayout(changed, left, top, right, bottom);
        if (readingHeight > 0) readingStrip.layout(0, Math.max(0, keyboard.getTop() - readingHeight),
                getWidth(), Math.max(readingHeight, keyboard.getTop()));
        if (!managesImeWindow) return;
        if (Build.VERSION.SDK_INT >= 30) updateSystemBottomOverlap();
        if (!keyboard.isTouchMode() || keyboard.getTop() >= 0) {
            lastShortWindowHeight = 0;
            return;
        }
        // After a hidden rotation the platform can lay out its old window
        // height even though the keyboard has already measured taller.
        // Keep the entire keyboard inside that frame for this pass.
        keyboard.layout(keyboard.getLeft(), 0, keyboard.getRight(), keyboard.getBottom());
        int keyboardHeight = keyboard.getMeasuredHeight();
        if (getHeight() != lastShortWindowHeight || keyboardHeight != lastClippedKeyboardHeight) {
            lastShortWindowHeight = getHeight();
            lastClippedKeyboardHeight = keyboardHeight;
            post(() -> {
                if (!isShown() || !keyboard.isTouchMode()
                        || keyboard.getMeasuredHeight() <= getHeight()) return;
                // Ask the window manager to apply the fresh measurement. Keep
                // WRAP_CONTENT so later resizing can still change the height.
                requestLayout();
                if (getContext() instanceof BopomofoImeService service) {
                    var window = service.getWindow().getWindow();
                    var attrs = window.getAttributes();
                    if (attrs.height == ViewGroup.LayoutParams.WRAP_CONTENT) {
                        window.setLayout(attrs.width, attrs.height);
                    }
                }
            });
        }
    }

    @android.annotation.TargetApi(30)
    private boolean updateSystemBottomOverlap() {
        WindowInsets rootInsets = getRootWindowInsets();
        if (rootInsets == null || getHeight() == 0) return false;

        getLocationOnScreen(locationOnScreen);
        int top = locationOnScreen[1];
        int bottom = top + getHeight();
        int navigation = rootInsets.getInsets(WindowInsets.Type.navigationBars()).bottom;
        int displayBottom = navigation > 0
                ? getContext().getSystemService(WindowManager.class).getCurrentWindowMetrics().getBounds().bottom
                : bottom;
        int caption = Build.VERSION.SDK_INT >= 36 ? rootInsets.getInsets(WindowInsets.Type.captionBar()).bottom : 0;
        int windowBottom = bottom;
        if (caption > 0) {
            // The IME control strip is attached to the window, while the
            // system navigation bar is attached to the display.
            View decor = getRootView();
            decor.getLocationOnScreen(locationOnScreen);
            windowBottom = locationOnScreen[1] + decor.getHeight();
        }
        keyboard.setSystemBottomInset(KeyboardHeight.systemBottomOverlap(top, bottom,
                displayBottom, navigation, windowBottom, caption));
        return true;
    }

    @Override protected void onMeasure(int widthMeasureSpec, int heightMeasureSpec) {
        if (readingHeight > 0) {
            int mode = MeasureSpec.getMode(heightMeasureSpec);
            int budget = Math.max(0, MeasureSpec.getSize(heightMeasureSpec) - readingHeight);
            keyboard.measure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(budget, mode));
            readingStrip.measure(widthMeasureSpec, MeasureSpec.makeMeasureSpec(readingHeight, MeasureSpec.EXACTLY));
            setMeasuredDimension(keyboard.getMeasuredWidth(),
                    resolveSize(keyboard.getMeasuredHeight() + readingHeight, heightMeasureSpec));
        } else {
            super.onMeasure(widthMeasureSpec, heightMeasureSpec);
        }
        int cappedHeight = keyboard.cappedTouchWindowHeight() + readingHeight;
        if (cappedHeight > getMeasuredHeight()) {
            setMeasuredDimension(getMeasuredWidth(), resolveSize(cappedHeight, heightMeasureSpec));
        }
    }
}
