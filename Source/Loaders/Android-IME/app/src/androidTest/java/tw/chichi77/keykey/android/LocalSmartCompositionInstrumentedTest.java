package tw.chichi77.keykey.android;

import static org.junit.Assert.*;
import android.text.Editable;
import android.text.Selection;
import android.text.SpannableStringBuilder;
import android.view.View;
import android.view.inputmethod.BaseInputConnection;
import android.view.inputmethod.EditorInfo;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import java.io.File;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.List;
import java.util.UUID;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Exercises the actual service host transaction without changing the system IME or user data. */
@RunWith(AndroidJUnit4.class)
public final class LocalSmartCompositionInstrumentedTest {
    @Test public void virtualAndTwoRowChineseAppearsImmediatelyWithoutRawPhonetics() {
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        var context = instrumentation.getTargetContext();
        instrumentation.runOnMainSync(() -> {
            for (boolean twoRows : new boolean[]{false, true}) {
                for (boolean omit : new boolean[]{false, true}) {
                    File user = new File(context.getCacheDir(), "local-smart-" + UUID.randomUUID() + ".db");
                    try {
                        File model = SharedModelDatabase.install(context);
                        try (HostInputEngine engine = new HostInputEngine(model.getAbsolutePath(), user.getAbsolutePath(),
                                ChineseInputMethod.SMART, BopomofoKeyboardLayout.STANDARD,
                                new TableInputOptions(ChineseInputMethod.SMART), false, true, value -> true)) {
                            engine.setHardwareTouchSmartEditing(twoRows);
                            engine.setTouchPhoneticGrid(omit);
                            var service = new BopomofoImeService();
                            set(service, "engine", engine);
                            set(service, "hardwareKeyboard", twoRows);
                            set(service, "hardwareSmartTwoRows", twoRows);
                            set(service, "lastSelectionStart", 0);
                            set(service, "lastSelectionEnd", 0);
                            set(service, "fieldPolicy", InputFieldPolicy.fromValues(
                                    android.text.InputType.TYPE_CLASS_TEXT, EditorInfo.IME_ACTION_SEARCH));
                            var connection = new RecordingConnection(new View(context));
                            if (omit) {
                                accepted(service, engine, connection, engine.handleSoftKey("f", true));
                                assertEquals("ㄑ", engine.pendingSmartReading());
                                assertEquals("", connection.buffer.toString());
                                accepted(service, engine, connection, engine.handleSoftKey("m", true));
                                assertEquals("", engine.pendingSmartReading());
                                assertEquals("去", connection.buffer.toString());
                                accepted(service, engine, connection, engine.backspace());
                                assertEquals("ㄑ", engine.pendingSmartReading());
                                assertEquals("", connection.buffer.toString());
                                accepted(service, engine, connection, engine.backspace());
                                assertEquals("", engine.pendingSmartReading());
                                assertEquals("", connection.buffer.toString());
                            }
                            for (char key : (omit ? "sucl" : "su3cl3").toCharArray()) {
                                accepted(service, engine, connection, engine.handleSoftKey(String.valueOf(key), omit));
                                assertEquals(String.join("", engine.touchSmartCells()), connection.buffer.toString());
                                assertFalse(connection.buffer.toString().matches(".*[\u3100-\u312f].*"));
                            }
                            assertEquals(List.of("你", "好"), engine.touchSmartCells());
                            accepted(service, engine, connection, engine.backspace());
                            for (char key : (omit ? "l" : "cl3").toCharArray())
                                accepted(service, engine, connection, engine.handleSoftKey(String.valueOf(key), omit));
                            assertEquals("你好", connection.buffer.toString());
                            assertTrue(engine.selectTouchSmartCell(0));
                            accepted(service, engine, connection, engine.selectDisplayedCandidate(0));
                            String expected = String.join("", engine.touchSmartCells());
                            assertEquals(expected, connection.buffer.toString());
                            int commitsBeforeEnter = connection.commits;
                            accepted(service, engine, connection, engine.enter());
                            assertEquals(expected, connection.buffer.toString());
                            assertEquals(commitsBeforeEnter, connection.commits);
                            assertEquals(0, connection.composingCalls);
                            assertEquals(0, connection.searches);
                            assertFalse(engine.hasComposition());
                            accepted(service, engine, connection, engine.enter());
                            assertEquals(1, connection.searches);
                            assertEquals(expected, connection.buffer.toString());
                            accepted(service, engine, connection, engine.finishCompositionForKeyboardHide());
                            accepted(service, engine, connection, engine.finishCompositionForKeyboardHide());
                            assertEquals(commitsBeforeEnter, connection.commits);
                            // Cross both the virtual and two-row eviction limits.
                            for (int count = 1; count <= 14; count++) {
                                for (char key : (omit ? "su" : "su3").toCharArray())
                                    accepted(service, engine, connection, engine.handleSoftKey(String.valueOf(key), omit));
                                assertEquals(expected + "你".repeat(count), connection.buffer.toString());
                            }
                            accepted(service, engine, connection, engine.backspace());
                            for (char key : (omit ? "u" : "su3").toCharArray())
                                accepted(service, engine, connection, engine.handleSoftKey(String.valueOf(key), omit));
                            String beforeHide = connection.buffer.toString();
                            accepted(service, engine, connection, engine.finishCompositionForKeyboardHide());
                            accepted(service, engine, connection, engine.finishCompositionForKeyboardHide());
                            assertEquals(beforeHide, connection.buffer.toString());
                            assertEquals(expected + "你".repeat(14), beforeHide);
                        }
                    } catch (Exception error) { throw new AssertionError(error); }
                    finally {
                        for (String suffix : new String[]{"", "-wal", "-shm"}) new File(user + suffix).delete();
                    }
                }
            }
        });
    }

    @Test public void singleRowDoesNotReserveExtraReadingHeight() {
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        var context = instrumentation.getTargetContext();
        instrumentation.runOnMainSync(() -> {
            var keyboard = new BopomofoKeyboardView(context);
            var root = new KeyboardInputView(context, keyboard, false);
            int width = View.MeasureSpec.makeMeasureSpec(1080, View.MeasureSpec.EXACTLY);
            int height = View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED);
            root.measure(width, height);
            root.layout(0, 0, root.getMeasuredWidth(), root.getMeasuredHeight());
            assertEquals(keyboard.getMeasuredHeight(), root.getMeasuredHeight());
            assertEquals(0, keyboard.getTop());
        });
    }

    private static final class RecordingConnection extends BaseInputConnection {
        final Editable buffer = new SpannableStringBuilder();
        int commits, composingCalls, searches;
        RecordingConnection(View target) { super(target, true); Selection.setSelection(buffer, 0); }
        @Override public Editable getEditable() { return buffer; }
        @Override public boolean commitText(CharSequence text, int cursor) {
            commits++; return super.commitText(text, cursor);
        }
        @Override public boolean setComposingText(CharSequence text, int cursor) {
            composingCalls++; return super.setComposingText(text, cursor);
        }
        @Override public boolean performEditorAction(int action) {
            assertEquals(EditorInfo.IME_ACTION_SEARCH, action); searches++; return true;
        }
    }
    private static void accepted(BopomofoImeService service, HostInputEngine engine,
            RecordingConnection connection, InputEngine.Result result) throws Exception {
        Method apply = BopomofoImeService.class.getDeclaredMethod("applyToConnection",
                android.view.inputmethod.InputConnection.class, InputEngine.Result.class, boolean.class);
        apply.setAccessible(true);
        assertTrue((Boolean) apply.invoke(service, connection, result, true));
        engine.acknowledgeHostEffects();
    }
    private static void set(Object target, String name, Object value) throws Exception {
        Field field = target.getClass().getDeclaredField(name); field.setAccessible(true); field.set(target, value);
    }
}
