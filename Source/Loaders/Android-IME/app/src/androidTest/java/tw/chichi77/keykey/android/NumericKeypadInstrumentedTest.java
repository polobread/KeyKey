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
                    var parent=new KeyboardInputView(context,old,false);
                    for(var mode:InputEngine.InputMode.values()) for(boolean shifted:new boolean[]{false,true}) {
                        old.setState(List.of(),"",false,List.of(),0,mode,shifted,false,false,false,0,1,-1,InputFieldPolicy.DEFAULT);
                        var before=draw(old);
                        parent.measure(View.MeasureSpec.makeMeasureSpec(1080,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(2400,View.MeasureSpec.AT_MOST));
                        parent.layout(0,0,parent.getMeasuredWidth(),parent.getMeasuredHeight());
                        old.setNumericKeypad(true, false);
                        draw(old);
                        old.setNumericKeypad(false, false);
                        var after=draw(old);
                        assertTrue(profile.id+"/"+orientation+"/"+mode+"/"+shifted,before.sameAs(after));
                    }
                }
                var before=KeyboardLayoutProfileSettings.options(context);
                preferences.edit().remove(NumericKeypadSettings.KEY_ENABLED)
                        .remove(NumericKeypadSettings.KEY_COMPUTER).commit();
                assertTrue(NumericKeypadSettings.enabled(context));
                assertFalse(NumericKeypadSettings.computer(context));
                NumericKeypadSettings.setEnabled(context,true);
                NumericKeypadSettings.setComputer(context,false);
                NumericKeypadSettings.setEnabled(context,false);
                assertFalse(NumericKeypadSettings.enabled(context));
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
    @Test public void numericRowsPreserveControlsAndUseTheOriginalTouchDispatch() {
        var instrumentation=InstrumentationRegistry.getInstrumentation();
        instrumentation.runOnMainSync(()->{
            var context=instrumentation.getTargetContext();
            for(var profile:KeyboardLayoutProfile.available()) for(var mode:List.of(BopomofoKeyboardView.Mode.PORTRAIT,BopomofoKeyboardView.Mode.LANDSCAPE))
                for(var position:KeyboardLayoutProfile.DeletePosition.values()) for(boolean integrated:new boolean[]{false,true}) for(boolean computer:new boolean[]{false,true}) {
                    var view=new BopomofoKeyboardView(context);
                    view.setMode(mode); view.setLayoutProfile(profile);
                    view.setLayoutOptions(KeyboardLayoutProfile.KeycapArea.SMALL,KeyboardLayoutProfile.FontSize.NORMAL,position);
                    view.setIntegratedBottomControls(integrated, integrated);
                    var events=new ArrayList<String>();
                    view.setListener(new BopomofoKeyboardView.Listener(){
                        public void onPress() {} public void onKey(String key){events.add(key);}
                        public void onCandidate(int index){} public void onSmartCell(int index){} public void onPage(int delta){}
                    });
                    view.setState(List.of(),"",false,List.of(),0,InputEngine.InputMode.NUMBER,false,false,false,false,0,1,-1,InputFieldPolicy.DEFAULT);
                    var before=draw(view);
                    var original=hits(view);
                    var controlActions = List.of("MODE", "SYMBOL", "SETTINGS", "SPACE", "BACKSPACE",
                            "ENTER", "SHIFT", "GLOBE", "DISMISS");
                    var controls = original.stream().filter(h -> controlActions.contains(h.key)).toList();
                    for(boolean shifted:new boolean[]{false,true}) {
                        view.setState(List.of(),"",false,List.of(),0,InputEngine.InputMode.NUMBER,shifted,false,false,false,0,1,-1,InputFieldPolicy.DEFAULT);
                        view.setNumericKeypad(true,computer);
                        var after=draw(view);
                        var numeric=hits(view);
                        if((profile.id.equals("aligned") || profile.split) && mode==BopomofoKeyboardView.Mode.PORTRAIT
                                && position==KeyboardLayoutProfile.DeletePosition.LEFT_OF_ENTER && !integrated) {
                            String name=(profile.split?"split-numeric-":"numeric-")+(computer?"computer":"phone")+"-"+(shifted?"shift":"base")+".png";
                            try(var output=new java.io.FileOutputStream(new java.io.File(context.getFilesDir(),name))) {
                                after.compress(Bitmap.CompressFormat.PNG,100,output);
                            } catch(java.io.IOException error) { throw new AssertionError(error); }
                        }
                        for(var control:controls) {
                            var actual=numeric.stream().filter(h->h.key.equals(control.key)&&h.bounds.equals(control.bounds)).findFirst().orElseThrow();
                            // The keys, hit targets and their painted pixels stay identical.
                            assertEquals(control.bounds,actual.bounds);
                            int x=(int)control.bounds.left,y=(int)control.bounds.top;
                            int w=(int)control.bounds.right-x,h=(int)control.bounds.bottom-y;
                            assertTrue(Bitmap.createBitmap(before,x,y,w,h).sameAs(Bitmap.createBitmap(after,x,y,w,h)));
                        }
                        if(profile.split) {
                            float right=(view.getWidth()+Math.min(80*view.getResources().getDisplayMetrics().density,view.getWidth()*.1f))/2;
                            float firstX=-1,previousY=-1;
                            for(String action:List.of("，","。","、","？")) {
                                var hit=numeric.stream().filter(h->h.key.equals(action)).findFirst().orElseThrow();
                                assertTrue("Punctuation must be on the right",hit.bounds.left>=right);
                                if(firstX<0) firstX=hit.bounds.left;
                                assertEquals(firstX,hit.bounds.left,.01);
                                int sampleX=(int)(hit.bounds.left+hit.bounds.width()*.25f);
                                int sampleY=(int)(hit.bounds.top+hit.bounds.height()*.25f);
                                var system=controls.stream().filter(h->h.key.equals("SHIFT")||h.key.equals("BACKSPACE")).findFirst().orElseThrow();
                                int systemX=(int)(system.bounds.left+system.bounds.width()*.25f);
                                int systemY=(int)(system.bounds.top+system.bounds.height()*.25f);
                                assertEquals("Full-width punctuation must use the system-key background",after.getPixel(systemX,systemY),after.getPixel(sampleX,sampleY));
                                assertTrue(hit.bounds.top>previousY); previousY=hit.bounds.top;
                                events.clear();tap(view,hit.bounds);assertEquals(List.of(action),events);
                            }
                            for(var hit:numeric) if("0123456789.=".contains(hit.key))
                                assertTrue("Digits must stay left",hit.bounds.right<view.getWidth()/2f);
                            events.clear();
                            tap(view,new android.graphics.RectF(view.getWidth()/2f-1,view.getHeight()/2f-1,view.getWidth()/2f+1,view.getHeight()/2f+1));
                            assertTrue("Centre gap must not send text",events.isEmpty());
                        }
                        var bottomOrder=computer ? List.of("0",".","=") : List.of(".","0","=");
                        var bottomHits=numeric.stream().filter(h->bottomOrder.contains(h.key))
                                .sorted(java.util.Comparator.comparingDouble(h->h.bounds.left)).toList();
                        assertEquals(bottomOrder,bottomHits.stream().map(KeyHit::key).toList());
                        events.clear();
                        for(var hit:bottomHits) tap(view,hit.bounds);
                        assertEquals(bottomOrder,events);
                        for(String action:List.of("1", shifted ? "&" : "(", shifted ? "\\" : "$", "+")) {
                            var hit=numeric.stream().filter(h->h.key.equals(action)).findFirst().orElseThrow();
                            events.clear(); tap(view,hit.bounds);
                            assertEquals(List.of(action),events);
                        }
                    }
                }
        });
    }
    private record KeyHit(String key, android.graphics.RectF bounds) {}
    private static List<KeyHit> hits(BopomofoKeyboardView view) {
        try {
            var field=BopomofoKeyboardView.class.getDeclaredField("hits"); field.setAccessible(true);
            var result=new ArrayList<KeyHit>();
            for(Object hit:(List<?>)field.get(view)) {
                var key=hit.getClass().getDeclaredMethod("key"); key.setAccessible(true);
                var bounds=hit.getClass().getDeclaredMethod("bounds"); bounds.setAccessible(true);
                var value=(String)key.invoke(hit);
                if(!value.isEmpty()) result.add(new KeyHit(value,new android.graphics.RectF((android.graphics.RectF)bounds.invoke(hit))));
            }
            return result;
        } catch(ReflectiveOperationException error) { throw new AssertionError(error); }
    }
    private static void tap(View view,android.graphics.RectF bounds) {
        long now=SystemClock.uptimeMillis();
        var down=MotionEvent.obtain(now,now,MotionEvent.ACTION_DOWN,bounds.centerX(),bounds.centerY(),0);
        var up=MotionEvent.obtain(now,now+10,MotionEvent.ACTION_UP,bounds.centerX(),bounds.centerY(),0);
        view.onTouchEvent(down); view.onTouchEvent(up); down.recycle(); up.recycle();
    }
    @Test public void englishEntryCyclesPagesAndKeepsTheSymbolPalettes() throws Exception {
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
                            service.onKey("@");
                            before += "@";
                            assertEquals(before, editor.getText().toString());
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
                        var keypad = (NumericKeypad) field(service, "numericKeypad");
                        service.onKey("MODE");
                        assertEquals(InputEngine.InputMode.BOPOMOFO, engine.inputMode());
                        service.onKey("MODE");
                        assertEquals(InputEngine.InputMode.ENGLISH, engine.inputMode());
                        service.onKey("SHIFT");
                        assertTrue(engine.isShifted());
                        service.onKey(KeyboardLayoutProfile.OPEN_NUMBER_SYMBOLS);
                        assertEquals(InputEngine.InputMode.NUMBER, engine.inputMode());
                        assertEquals(enabled, keypad.showsKeypad(engine.inputMode()));
                        assertFalse(engine.isShifted());

                        String before = editor.getText().toString();
                        if (enabled) {
                            service.onKey("1");
                            before += "1";
                            assertEquals(before, editor.getText().toString());
                            service.onKey("SHIFT");
                            assertFalse(keypad.showsKeypad(engine.inputMode()));
                            assertFalse(engine.isShifted());
                        }
                        service.onKey("SYMBOL");
                        assertEquals(4, engine.pageCount());
                        assertEquals("@", engine.displayedCandidates().get(2));
                        service.onCandidate(2);
                        before += "@";
                        service.onKey("SHIFT");
                        assertTrue(engine.isShifted());
                        service.onKey("▽");
                        before += "▽";
                        service.onKey("SHIFT");
                        assertEquals(enabled, keypad.showsKeypad(engine.inputMode()));
                        assertFalse(engine.isShifted());
                        assertEquals(before, editor.getText().toString());

                        service.onKey(enabled ? "MODE" : KeyboardLayoutProfile.RETURN_TO_ENGLISH);
                        assertEquals(InputEngine.InputMode.ENGLISH, engine.inputMode());
                        assertTrue(engine.isShifted());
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
