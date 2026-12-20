package tw.chichi77.keykey.android;

import android.view.View;

final class UiInsets {
    private UiInsets() {}

    static void applySystemPadding(View view, int left, int top, int right, int bottom) {
        view.setPadding(left, top, right, bottom);
    }
}
