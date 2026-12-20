package tw.chichi77.keykey.android;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.text.TextUtils;

import java.util.List;

final class FloatingCandidateWindow {
    private String selectionKeys = "123456789";
    void setSelectionKeys(String value) { selectionKeys = value; }
    interface Listener {
        void onPress();
        void onCandidate(int displayedIndex);
        void onWindowUnavailable(CandidateWindowSettings.Failure failure);
    }

    private static final int VERTICAL_WIDTH_DP = 96;
    private static final int VERTICAL_ROW_HEIGHT_DP = 40;
    private static final int HORIZONTAL_CELL_WIDTH_DP = 68;
    private static final int HORIZONTAL_HEIGHT_DP = 48;
    private static final int SUPPORT_FOOTER_HEIGHT_DP = 30;
    private static final int MAX_TOKEN_RETRIES = 15;
    private static final long TOKEN_RETRY_DELAY_MS = 100;

    private final Context context;
    private final View tokenView;
    private final WindowManager windowManager;
    private final LinearLayout content;
    private final Listener listener;
    private final WindowManager.LayoutParams windowParameters;

    private boolean added;
    private RectF cursorAnchor;
    private List<String> candidates = List.of();
    private int highlightedIndex = -1;
    private int tokenRetryCount;
    private boolean supportPromptVisible;
    private final Runnable windowRetry = this::showOrMove;
    private CandidateWindowSettings.Layout layout = CandidateWindowSettings.Layout.VERTICAL;

    FloatingCandidateWindow(Context context, View tokenView, Listener listener) {
        this.context = context;
        this.tokenView = tokenView;
        this.listener = listener;
        windowManager = (WindowManager) context.getSystemService(Context.WINDOW_SERVICE);

        content = new LinearLayout(context);
        if (Build.VERSION.SDK_INT >= 21) content.setElevation(dp(8));
        if (Build.VERSION.SDK_INT >= 21) content.setClipToOutline(true);

        windowParameters = new WindowManager.LayoutParams();
        windowParameters.type = WindowManager.LayoutParams.TYPE_APPLICATION_SUB_PANEL;
        windowParameters.format = PixelFormat.TRANSLUCENT;
        windowParameters.gravity = Gravity.TOP | Gravity.START;
        windowParameters.flags = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                | WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN;
        windowParameters.setTitle("KeyKey candidate window");
    }

    void update(List<String> candidates, int highlightedIndex,
                CandidateWindowSettings.Layout layout, RectF cursorAnchor) {
        update(candidates, highlightedIndex, layout, cursorAnchor, false);
    }

    void update(List<String> candidates, int highlightedIndex,
                CandidateWindowSettings.Layout layout, RectF cursorAnchor,
                boolean supportPromptVisible) {
        this.candidates = List.copyOf(candidates);
        this.supportPromptVisible = supportPromptVisible;
        this.highlightedIndex = highlightedIndex;
        this.layout = layout;
        this.cursorAnchor = cursorAnchor == null ? null : new RectF(cursorAnchor);
        if (candidates.isEmpty()) {
            tokenRetryCount = 0;
            hide();
            return;
        }
        rebuildContent();
        showOrMove();
    }

    void updateCursorAnchor(RectF cursorAnchor) {
        this.cursorAnchor = cursorAnchor == null ? null : new RectF(cursorAnchor);
        if (added) showOrMove();
    }

    void hide() {
        tokenView.removeCallbacks(windowRetry);
        tokenRetryCount = 0;
        candidates = List.of();
        if (!added || windowManager == null) return;
        try {
            windowManager.removeViewImmediate(content);
        } catch (IllegalArgumentException ignored) {
            // The IME window may already have been detached by the system.
        }
        added = false;
    }

    private void rebuildContent() {
        content.removeAllViews();
        boolean horizontal = layout == CandidateWindowSettings.Layout.HORIZONTAL;
        content.setOrientation(LinearLayout.VERTICAL);
        content.setBackground(windowBackground());

        Rect safeBounds = safeBounds();
        TextView supportFooter = supportPromptVisible ? createSupportFooter(horizontal) : null;
        int footerHeight = supportPromptVisible
                ? Math.min(dp(SUPPORT_FOOTER_HEIGHT_DP), safeBounds.height()) : 0;
        int separatorHeight = supportPromptVisible
                ? Math.min(dp(1), safeBounds.height() - footerHeight) : 0;
        int availableCandidateHeight = Math.max(0,
                safeBounds.height() - footerHeight - separatorHeight);
        int horizontalWidth = dp(HORIZONTAL_CELL_WIDTH_DP) * candidates.size();
        if (supportFooter != null) {
            // Keep all six footer characters visible even with a single candidate.
            horizontalWidth = Math.max(horizontalWidth,
                    Math.round(supportFooter.getPaint().measureText(supportFooter.getText().toString()))
                            + dp(20));
        }
        horizontalWidth = Math.min(safeBounds.width(), horizontalWidth);
        int cellWidth = candidates.isEmpty() ? 0 : horizontalWidth / candidates.size();
        float horizontalTextSize = cellWidth < dp(46) ? 10 : cellWidth < dp(58) ? 12 : 15;
        int horizontalHeight = Math.min(dp(HORIZONTAL_HEIGHT_DP), availableCandidateHeight);
        int verticalRowHeight = Math.min(dp(VERTICAL_ROW_HEIGHT_DP),
                availableCandidateHeight / candidates.size());
        LinearLayout candidateList = new LinearLayout(context);
        candidateList.setOrientation(horizontal ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        content.addView(candidateList, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        CandidateColorSettings.CandidateColor candidateColor = CandidateColorSettings.color(context, false);
        int highlightColor = CandidateColorSettings.backgroundColor(candidateColor);
        int highlightTextColor = CandidateColorSettings.textColor(candidateColor);

        for (int index = 0; index < candidates.size(); index++) {
            String candidate = candidates.get(index);
            TextView item = new TextView(context);
            String key = index < selectionKeys.length() ? String.valueOf(selectionKeys.charAt(index)) : Integer.toString(index + 1);
            item.setText(key + (horizontal ? " " : "  ") + CandidateDisplayText.elide(candidate));
            item.setContentDescription(context.getString(
                    R.string.floating_candidate_description, index + 1, candidate));
            item.setSingleLine(true);
            item.setEllipsize(TextUtils.TruncateAt.END);
            item.setGravity(horizontal ? Gravity.CENTER : Gravity.CENTER_VERTICAL | Gravity.START);
            item.setTextSize(TypedValue.COMPLEX_UNIT_DIP,
                    horizontal ? horizontalTextSize : 18);
            item.setPadding(horizontal ? dp(2) : dp(4), 0,
                    horizontal ? dp(2) : dp(4), 0);
            boolean highlighted = index == highlightedIndex;
            item.setTextColor(highlighted ? highlightTextColor : Color.rgb(24, 31, 44));
            item.setBackgroundColor(highlighted
                    ? highlightColor : Color.TRANSPARENT);
            final int selectedIndex = index;
            item.setOnClickListener(view -> {
                listener.onPress();
                listener.onCandidate(selectedIndex);
            });

            LinearLayout.LayoutParams itemParameters;
            if (horizontal) {
                itemParameters = new LinearLayout.LayoutParams(
                        0, horizontalHeight, 1f);
            } else {
                itemParameters = new LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT, verticalRowHeight);
            }
            candidateList.addView(item, itemParameters);
        }

        if (supportFooter != null) {
            View separator = new View(context);
            separator.setBackgroundColor(Color.rgb(218, 223, 232));
            content.addView(separator, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, separatorHeight));
            content.addView(supportFooter, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, footerHeight));
        }
        windowParameters.width = horizontal ? horizontalWidth
                : Math.min(safeBounds.width(), dp(VERTICAL_WIDTH_DP));
        windowParameters.height = (horizontal ? horizontalHeight
                : verticalRowHeight * candidates.size()) + footerHeight + separatorHeight;
    }

    private TextView createSupportFooter(boolean horizontal) {
        TextView footer = new TextView(context);
        footer.setText(R.string.supporter_prompt);
        footer.setSingleLine(true);
        footer.setTextColor(Color.rgb(92, 102, 119));
        footer.setTextSize(TypedValue.COMPLEX_UNIT_DIP, horizontal ? 15 : 13);
        footer.setGravity(Gravity.CENTER_VERTICAL | (horizontal ? Gravity.END : Gravity.CENTER_HORIZONTAL));
        footer.setPadding(horizontal ? dp(10) : dp(4), 0,
                horizontal ? dp(10) : dp(4), 0);
        // This is explanatory text, not a candidate or a purchase action.
        footer.setClickable(false);
        footer.setFocusable(false);
        return footer;
    }

    private void showOrMove() {
        tokenView.removeCallbacks(windowRetry);
        if (windowManager == null || candidates.isEmpty()) return;
        if (tokenView.getWindowToken() == null) {
            retryOrFallback(CandidateWindowSettings.Failure.TOKEN);
            return;
        }

        Rect safeBounds = safeBounds();
        int gap = dp(4);
        int width = windowParameters.width;
        int height = windowParameters.height;
        int x;
        int y;
        if (cursorAnchor != null) {
            x = Math.round(cursorAnchor.left);
            int below = Math.round(cursorAnchor.bottom) + gap;
            int above = Math.round(cursorAnchor.top) - height - gap;
            y = below + height <= safeBounds.bottom ? below : above;
        } else {
            x = safeBounds.centerX() - width / 2;
            y = safeBounds.bottom - height - dp(12);
        }
        windowParameters.x = clamp(x, safeBounds.left, safeBounds.right - width);
        windowParameters.y = clamp(y, safeBounds.top, safeBounds.bottom - height);
        windowParameters.token = tokenView.getWindowToken();

        try {
            if (added) windowManager.updateViewLayout(content, windowParameters);
            else {
                windowManager.addView(content, windowParameters);
                added = true;
            }
            tokenRetryCount = 0;
        } catch (WindowManager.BadTokenException | WindowManager.InvalidDisplayException
                | SecurityException | IllegalStateException error) {
            if (added) {
                try {
                    windowManager.removeViewImmediate(content);
                } catch (IllegalArgumentException ignored) {
                    // The IME window may already have been detached by the system.
                }
            }
            added = false;
            retryOrFallback(CandidateWindowSettings.Failure.ATTACH);
        }
    }

    private void retryOrFallback(CandidateWindowSettings.Failure failure) {
        if (++tokenRetryCount <= MAX_TOKEN_RETRIES) {
            tokenView.removeCallbacks(windowRetry);
            tokenView.postDelayed(windowRetry, TOKEN_RETRY_DELAY_MS);
        } else {
            hide();
            listener.onWindowUnavailable(failure);
        }
    }

    private Rect safeBounds() {
        Rect bounds;
        if (Build.VERSION.SDK_INT < 23) return new Rect();
        WindowInsets windowInsets;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            android.view.WindowMetrics metrics = windowManager.getCurrentWindowMetrics();
            bounds = new Rect(metrics.getBounds());
            windowInsets = metrics.getWindowInsets();
        } else {
            DisplayMetrics metrics = new DisplayMetrics();
            windowManager.getDefaultDisplay().getRealMetrics(metrics);
            bounds = new Rect(0, 0, metrics.widthPixels, metrics.heightPixels);
            windowInsets = tokenView.getRootWindowInsets();
        }

        if (windowInsets == null) return bounds;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Insets insets = windowInsets.getInsetsIgnoringVisibility(
                    WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            bounds.left += insets.left;
            bounds.top += insets.top;
            bounds.right -= insets.right;
            bounds.bottom -= insets.bottom;
        } else {
            bounds.left += windowInsets.getStableInsetLeft();
            bounds.top += windowInsets.getStableInsetTop();
            bounds.right -= windowInsets.getStableInsetRight();
            bounds.bottom -= windowInsets.getStableInsetBottom();
        }
        return bounds;
    }

    private GradientDrawable windowBackground() {
        GradientDrawable background = new GradientDrawable();
        background.setColor(Color.rgb(244, 247, 252));
        background.setCornerRadius(dp(7));
        background.setStroke(dp(1), Color.rgb(92, 102, 119));
        return background;
    }

    private int clamp(int value, int minimum, int maximum) {
        if (maximum < minimum) return minimum;
        return Math.max(minimum, Math.min(maximum, value));
    }

    private int dp(float value) {
        return Math.round(value * context.getResources().getDisplayMetrics().density);
    }
}
