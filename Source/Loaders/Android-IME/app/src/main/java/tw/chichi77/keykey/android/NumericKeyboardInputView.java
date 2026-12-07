package tw.chichi77.keykey.android;
import android.content.Context;
import android.view.View;
import android.widget.FrameLayout;

/** Adds a separate page without modifying the traditional view or its measured geometry. */
final class NumericKeyboardInputView extends KeyboardInputView {
    final NumericKeypadView numeric;
    NumericKeyboardInputView(Context context, BopomofoKeyboardView keyboard) {
        super(context, keyboard);
        numeric = new NumericKeypadView(context);
        addView(numeric, new FrameLayout.LayoutParams(0,0));
        numeric.setVisibility(View.GONE);
    }
    void showNumeric(boolean show) {
        if ((numeric.getVisibility()==View.VISIBLE)==show) return;
        numeric.cancelPress();
        numeric.setVisibility(show ? View.VISIBLE : View.GONE);
        keyboard.setVisibility(show ? View.INVISIBLE : View.VISIBLE);
        requestLayout();
    }
    @Override protected void onLayout(boolean changed,int left,int top,int right,int bottom) {
        super.onLayout(changed,left,top,right,bottom);
        var edges=keyboard.visibleTouchEdges();
        int y=keyboard.getBottom()-edges.top();
        numeric.measure(MeasureSpec.makeMeasureSpec(keyboard.getWidth(),MeasureSpec.EXACTLY),
                MeasureSpec.makeMeasureSpec(Math.max(0,edges.contentHeight()),MeasureSpec.EXACTLY));
        numeric.layout(keyboard.getLeft(),y,keyboard.getRight(),y+edges.contentHeight());
    }
}
