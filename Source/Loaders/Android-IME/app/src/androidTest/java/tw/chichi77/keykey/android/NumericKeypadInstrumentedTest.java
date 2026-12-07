package tw.chichi77.keykey.android;

import static org.junit.Assert.*;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.View;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import java.util.ArrayList;
import java.util.List;
import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public final class NumericKeypadInstrumentedTest {
    @Test public void numericPageNeverChangesTraditionalRenderingOrSettings() {
        var instrumentation=InstrumentationRegistry.getInstrumentation();
        instrumentation.runOnMainSync(()->{
            var context=instrumentation.getTargetContext();
            var preferences=CandidateWindowSettings.preferences(context);
            var saved=preferences.getAll();
            try {
                for(var profile:KeyboardLayoutProfile.available()) for(var orientation:BopomofoKeyboardView.Mode.values()) {
                    if(orientation==BopomofoKeyboardView.Mode.HARDWARE_FLOATING) continue;
                    var old=new BopomofoKeyboardView(context);
                    old.setMode(orientation);
                    old.setKeyPreviewEnabled(false);
                    old.setLayoutProfile(profile);
                    old.setLayoutOptions(KeyboardLayoutProfile.KeycapArea.LARGE,KeyboardLayoutProfile.FontSize.EXTRA_LARGE,KeyboardLayoutProfile.DeletePosition.LEFT_OF_ENTER);
                    var parent=new NumericKeyboardInputView(context,old);
                    for(var mode:InputEngine.InputMode.values()) for(boolean shifted:new boolean[]{false,true}) {
                        old.setState(List.of(),"",false,List.of(),0,mode,shifted,false,false,false,0,1,-1,InputFieldPolicy.DEFAULT);
                        var before=draw(old);
                        parent.measure(View.MeasureSpec.makeMeasureSpec(1080,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(2400,View.MeasureSpec.AT_MOST));
                        parent.layout(0,0,parent.getMeasuredWidth(),parent.getMeasuredHeight());
                        parent.showNumeric(true);
                        parent.numeric.configure(false,false,InputFieldPolicy.DEFAULT);
                        parent.showNumeric(false);
                        var after=draw(old);
                        assertTrue(profile.id+"/"+orientation+"/"+mode+"/"+shifted,before.sameAs(after));
                    }
                }
                var before=KeyboardLayoutProfileSettings.options(context);
                NumericKeypadSettings.setEnabled(context,true);
                NumericKeypadSettings.setComputer(context,false);
                NumericKeypadSettings.setEnabled(context,false);
                assertEquals(before,KeyboardLayoutProfileSettings.options(context));
            } finally {
                // Only these two keys are touched; preserve every pre-existing value.
                var editor=preferences.edit();
                for(String key:List.of(NumericKeypadSettings.KEY_ENABLED,NumericKeypadSettings.KEY_COMPUTER)) {
                    if(saved.containsKey(key)) editor.putBoolean(key,(Boolean)saved.get(key)); else editor.remove(key);
                }
                editor.commit();
            }
        });
    }
    @Test public void controlsFollowIntegrationAndTouchesUseOnlyTheNumericView() {
        var instrumentation=InstrumentationRegistry.getInstrumentation();
        instrumentation.runOnMainSync(()->{
            var view=new NumericKeypadView(instrumentation.getTargetContext());
            var events=new ArrayList<String>();
            view.setListener(new BopomofoKeyboardView.Listener(){
                public void onPress() {} public void onKey(String key){events.add(key);}
                public void onCandidate(int index){} public void onSmartCell(int index){} public void onPage(int delta){}
            });
            view.measure(View.MeasureSpec.makeMeasureSpec(1080,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(720,View.MeasureSpec.EXACTLY));
            view.layout(0,0,1080,720);
            float margin=3*view.getResources().getDisplayMetrics().density;
            for(boolean integrated:new boolean[]{false,true}) {
                view.configure(true,integrated,InputFieldPolicy.DEFAULT);
                var bitmap=Bitmap.createBitmap(1080,720,Bitmap.Config.ARGB_8888); view.draw(new Canvas(bitmap));
                for (String literal : List.of("*", "#")) {
                    var key = view.keys().stream().filter(k -> k.action().equals(literal)).findFirst().orElseThrow();
                    int x = Math.round(key.left() + margin + 6 * view.getResources().getDisplayMetrics().density);
                    int y = Math.round(key.top() + margin + 6 * view.getResources().getDisplayMetrics().density);
                    assertEquals(android.graphics.Color.WHITE, bitmap.getPixel(x, y));
                }
                assertEquals(integrated,view.keys().stream().anyMatch(k->k.action().equals("GLOBE")));
                assertEquals(integrated,view.keys().stream().anyMatch(k->k.action().equals("DISMISS")));
                for(String action:List.of("1","BACKSPACE","SPACE","SYMBOL")) {
                    var key=view.keys().stream().filter(k->k.action().equals(action)).findFirst().orElseThrow();
                    float x=(key.left()+key.right())/2+margin,y=(key.top()+key.bottom())/2+margin;
                    long now=SystemClock.uptimeMillis();
                    var down=MotionEvent.obtain(now,now,MotionEvent.ACTION_DOWN,x,y,0);
                    var up=MotionEvent.obtain(now,now+10,MotionEvent.ACTION_UP,x,y,0);
                    events.clear(); view.onTouchEvent(down);view.onTouchEvent(up);down.recycle();up.recycle();
                    assertEquals(List.of(action),events);
                }
            }
        });
    }
    @Test public void normalSymbolsKeepFullWidthCandidatesAndOnlyNumberModeCyclesPages() throws Exception {
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        var context = instrumentation.getTargetContext();
        assertTrue("Select KeyKey on the isolated emulator", android.provider.Settings.Secure.getString(
                context.getContentResolver(), android.provider.Settings.Secure.DEFAULT_INPUT_METHOD)
                .contains(context.getPackageName()));
        var preferences = CandidateWindowSettings.preferences(context);
        var saved = preferences.getAll();
        try {
            for (boolean enabled : new boolean[]{false, true}) {
                NumericKeypadSettings.setEnabled(context, enabled);
                NumericKeypadSettings.setComputer(context, true);
                var activity = instrumentation.startActivitySync(new android.content.Intent()
                        .setClassName(context, "tw.chichi77.keykey.android.ImeTestActivity")
                        .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK | android.content.Intent.FLAG_ACTIVITY_CLEAR_TASK));
                try {
                    IntegratedBottomControlsInstrumentedTest.showEditorKeyboard(activity, context);
                    instrumentation.runOnMainSync(() -> {
                        var keyboard = IntegratedBottomControlsInstrumentedTest.findKeyboard();
                        var service = (BopomofoImeService) keyboard.getContext();
                        var engine = (InputEngine) field(service, "engine");
                        var editor = IntegratedBottomControlsInstrumentedTest.findEditor(
                                activity.findViewById(android.R.id.content));
                        for (var mode : List.of(InputEngine.InputMode.BOPOMOFO, InputEngine.InputMode.ENGLISH)) {
                            for (int count = 0; engine.inputMode() != mode && count < 3; count++) service.onKey("MODE");
                            assertEquals(mode, engine.inputMode());
                            String before = editor.getText().toString();
                            service.onKey("SYMBOL");
                            assertEquals("Normal SYMBOL must not switch input mode, grid=" + enabled, mode, engine.inputMode());
                            assertEquals(10, engine.pageCount());
                            for (int page = 0; page < 10; page++) {
                                assertEquals(InputEngine.SYMBOLS.subList(page * 9, page * 9 + 9), engine.displayedCandidates());
                                if (page < 9) service.onPage(1);
                            }
                            service.onPage(-9);
                            service.onCandidate(0);
                            assertEquals(before + "，", editor.getText().toString());
                            assertEquals(mode, engine.inputMode());
                        }
                        service.onKey("MODE"); // English -> number through the original mode key.
                        assertEquals(InputEngine.InputMode.NUMBER, engine.inputMode());
                        var parent = (NumericKeyboardInputView) field(service, "numericInputView");
                        assertEquals(enabled, parent.numeric.isShown());
                        if (enabled) {
                            service.onKey("SYMBOL");
                            assertFalse(parent.numeric.isShown());
                            assertFalse(engine.isShifted());
                            service.onKey("SYMBOL");
                            assertFalse(parent.numeric.isShown());
                            assertTrue(engine.isShifted());
                            service.onKey("SYMBOL");
                            assertTrue(parent.numeric.isShown());
                            assertEquals(InputEngine.InputMode.NUMBER, engine.inputMode());
                        }
                        service.onKey("MODE");
                        assertEquals(InputEngine.InputMode.BOPOMOFO, engine.inputMode());
                    });
                } finally { instrumentation.runOnMainSync(activity::finish); }
            }
        } finally {
            var editor = preferences.edit();
            for (String key : List.of(NumericKeypadSettings.KEY_ENABLED, NumericKeypadSettings.KEY_COMPUTER)) {
                if (saved.containsKey(key)) editor.putBoolean(key, (Boolean) saved.get(key)); else editor.remove(key);
            }
            editor.commit();
        }
    }
    private static Object field(Object target, String name) {
        try {
            var field = BopomofoImeService.class.getDeclaredField(name);
            field.setAccessible(true);
            return field.get(target);
        } catch (ReflectiveOperationException error) { throw new AssertionError(error); }
    }
    private Bitmap draw(View view) {
        view.measure(View.MeasureSpec.makeMeasureSpec(1080,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(2400,View.MeasureSpec.AT_MOST));
        view.layout(0,0,view.getMeasuredWidth(),view.getMeasuredHeight());
        var bitmap=Bitmap.createBitmap(view.getWidth(),view.getHeight(),Bitmap.Config.ARGB_8888);view.draw(new Canvas(bitmap));return bitmap;
    }
}
