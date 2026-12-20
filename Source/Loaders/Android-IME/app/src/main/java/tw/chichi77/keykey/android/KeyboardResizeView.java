package tw.chichi77.keykey.android;

import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.Button;
import android.widget.LinearLayout;

/** Edits a bottom-aligned keyboard preview without opening the system IME. */
final class KeyboardResizeView extends KeyboardInputView {
    private static final int CONTROL_HEIGHT_DP = 44;

    private final LinearLayout resizeToolbar;
    private final Button bottomHandle;
    private final Runnable closeEditor;
    private KeyboardEdgeGeometry startingEdges;
    private KeyboardEdgeGeometry previewEdges;
    private boolean landscape;
    private boolean restoreDefaults;
    private Drag drag;

    private record Drag(int pointer, float startY, boolean top, KeyboardEdgeGeometry visible,
                        KeyboardEdgeGeometry before, int minContent, int maxContent,
                        int maxExtent, int maxGap) {
        KeyboardEdgeGeometry at(float screenY) {
            return visible.drag(top, Math.round(startY - screenY), minContent, maxContent,
                    maxExtent, maxGap);
        }
    }

    KeyboardResizeView(KeyboardResizeActivity context, BopomofoKeyboardView keyboard) {
        // The settings Activity already pads its content above the system bars.
        super(context, keyboard, false);
        closeEditor = context::finish;
        resizeToolbar = toolbar();
        addAction(resizeToolbar, R.string.keyboard_resize_reset, this::resetResize, 1);
        Button topHandle = button(R.string.keyboard_resize_top_label);
        topHandle.setContentDescription(context.getString(R.string.keyboard_resize_top));
        configureHandle(topHandle, true);
        resizeToolbar.addView(topHandle, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.MATCH_PARENT, 1.4f));
        addAction(resizeToolbar, R.string.keyboard_resize_cancel, closeEditor, 1);
        addAction(resizeToolbar, R.string.keyboard_resize_done, this::finishResize, 1);

        bottomHandle = button(R.string.keyboard_resize_bottom_up);
        bottomHandle.setContentDescription(context.getString(R.string.keyboard_resize_bottom));
        configureHandle(bottomHandle, false);
        bottomHandle.setVisibility(INVISIBLE);
        addView(bottomHandle, new LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT,
                dp(CONTROL_HEIGHT_DP), Gravity.TOP | Gravity.CENTER_HORIZONTAL));
    }

    private void beginResize() {
        KeyboardEdgeGeometry edges = keyboard.visibleTouchEdges();
        if (edges.contentHeight() <= 0) return;
        landscape = keyboard.mode() == BopomofoKeyboardView.Mode.LANDSCAPE;
        startingEdges = edges;
        previewEdges = edges;
        updateBottomHandle();
        resizeToolbar.setVisibility(VISIBLE);
        bottomHandle.setVisibility(VISIBLE);
    }

    private boolean isResizing() {
        return previewEdges != null;
    }

    private void resetResize() {
        if (!isResizing()) return;
        restoreDefaults = true;
        preview(new KeyboardEdgeGeometry(keyboard.defaultTouchHeight(), 0));
    }

    private void finishResize() {
        if (isResizing() && (restoreDefaults || !previewEdges.equals(startingEdges))) {
            var size = new KeyboardSizeSettings.Size(
                    previewEdges.contentHeight() / (float) keyboard.defaultTouchHeight(),
                    previewEdges.bottom() / density());
            KeyboardSizeSettings.setSize(getContext(), landscape, size);
        }
        closeEditor.run();
    }

    private void preview(KeyboardEdgeGeometry edges) {
        if (edges.equals(previewEdges)) return;
        previewEdges = edges;
        keyboard.setResizePreview(edges);
        updateBottomHandle();
    }

    private void updateBottomHandle() {
        bottomHandle.setText(previewEdges.bottom() == 0
                ? R.string.keyboard_resize_bottom_up : R.string.keyboard_resize_bottom_label);
    }

    private LinearLayout toolbar() {
        LinearLayout bar = new LinearLayout(getContext());
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setVisibility(INVISIBLE);
        addView(bar, new LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                dp(CONTROL_HEIGHT_DP), Gravity.TOP));
        return bar;
    }

    private void addAction(LinearLayout bar, int label, Runnable action, float weight) {
        Button button = button(label);
        button.setOnClickListener(view -> action.run());
        bar.addView(button, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, weight));
    }

    private Button button(int label) {
        Button button = new Button(getContext());
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(13);
        button.setMinWidth(0);
        button.setMinimumWidth(0);
        button.setPadding(dp(2), 0, dp(2), 0);
        button.setFocusable(false);
        return button;
    }

    private void configureHandle(Button handle, boolean top) {
        handle.setOnTouchListener((view, event) -> onResizeTouch(event, top));
        handle.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override public void onInitializeAccessibilityNodeInfo(View host, AccessibilityNodeInfo info) {
                super.onInitializeAccessibilityNodeInfo(host, info);
                if (!isResizing()) return;
                info.setScrollable(true);
                if (Build.VERSION.SDK_INT >= 21) {
                    info.removeAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK);
                }
                if (!step(top, 1).equals(previewEdges)) {
                    addResizeAction(info, AccessibilityNodeInfo.ACTION_SCROLL_FORWARD,
                            R.string.keyboard_resize_step_up);
                }
                if (!step(top, -1).equals(previewEdges)) {
                    addResizeAction(info, AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD,
                            R.string.keyboard_resize_step_down);
                }
            }

            @Override public boolean performAccessibilityAction(View host, int action, Bundle args) {
                if (isResizing() && (action == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
                        || action == AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD)) {
                    preview(step(top, action == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD ? 1 : -1));
                    return true;
                }
                return super.performAccessibilityAction(host, action, args);
            }
        });
    }

    private void addResizeAction(AccessibilityNodeInfo info, int action, int label) {
        if (Build.VERSION.SDK_INT >= 21) {
            info.addAction(new AccessibilityNodeInfo.AccessibilityAction(action, getContext().getString(label)));
        } else {
            info.addAction(action);
        }
    }

    private KeyboardEdgeGeometry step(boolean top, int direction) {
        return dragFrom(top, -1, 0).at(-direction * dp(4));
    }

    private Drag dragFrom(boolean top, int pointer, float screenY) {
        KeyboardEdgeGeometry visible = keyboard.visibleTouchEdges();
        return new Drag(pointer, screenY, top, visible, previewEdges,
                Math.min(visible.contentHeight(), keyboard.minimumTouchHeight()),
                keyboard.maximumTouchHeight(), keyboard.maximumResizeExtent(getHeight()),
                dp(KeyboardSizeSettings.MAX_BOTTOM_GAP_DP));
    }

    private boolean onResizeTouch(MotionEvent event, boolean top) {
        if (!isResizing()) return true;
        int action = event.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN) {
            if (drag == null) {
                float pointerY = screenY(event, 0);
                if (!Float.isFinite(pointerY)) return true;
                drag = dragFrom(top, event.getPointerId(0), pointerY);
                keyboard.setResizeDragActive(true);
                requestDisallowInterceptTouchEvent(true);
            }
            return true;
        }
        if (drag == null || drag.top() != top) return true;
        if (action == MotionEvent.ACTION_CANCEL) {
            preview(drag.before());
            endResizeDrag();
        } else if (action == MotionEvent.ACTION_MOVE || action == MotionEvent.ACTION_UP
                || action == MotionEvent.ACTION_POINTER_UP) {
            int index = event.findPointerIndex(drag.pointer());
            if (action == MotionEvent.ACTION_POINTER_UP && index != event.getActionIndex()) return true;
            if (index >= 0) {
                float pointerY = screenY(event, index);
                if (Float.isFinite(pointerY)) {
                    KeyboardEdgeGeometry next = drag.at(pointerY);
                    if (!next.equals(drag.visible()) || !previewEdges.equals(drag.before())) preview(next);
                }
            }
            if (action != MotionEvent.ACTION_MOVE) endResizeDrag();
        }
        return true;
    }

    private void endResizeDrag() {
        drag = null;
        keyboard.setResizeDragActive(false);
    }

    private static float screenY(MotionEvent event, int pointer) {
        // The keyboard edge moves during a resize, so its local coordinates drift.
        return Build.VERSION.SDK_INT >= 29 ? event.getRawY(pointer)
                : event.getRawY() + event.getY(pointer) - event.getY(0);
    }

    private int dp(float value) {
        return Math.round(value * density());
    }

    private float density() {
        return getResources().getDisplayMetrics().density;
    }

    @Override protected void onLayout(boolean changed, int left, int top, int right, int bottom) {
        super.onLayout(changed, left, top, right, bottom);
        int keyboardTop = keyboard.getTop();
        if (!isResizing()) beginResize();
        if (isResizing()) {
            layoutAt(resizeToolbar, 0, keyboardTop);
            KeyboardEdgeGeometry edges = keyboard.visibleTouchEdges();
            int handleHeight = bottomHandle.getMeasuredHeight();
            int handleTop = Math.max(keyboardTop, keyboardTop + edges.contentHeight()
                    - handleHeight);
            layoutAt(bottomHandle, (getWidth() - bottomHandle.getMeasuredWidth()) / 2, handleTop);
        }
    }

    private static void layoutAt(View view, int left, int top) {
        view.layout(left, top, left + view.getMeasuredWidth(), top + view.getMeasuredHeight());
    }

    @Override protected void onDetachedFromWindow() {
        endResizeDrag();
        super.onDetachedFromWindow();
    }
}
