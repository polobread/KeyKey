package tw.chichi77.keykey.android;

import static org.junit.Assert.*;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.MotionEvent;
import android.view.View;

import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;

import java.util.ArrayList;
import java.util.List;

import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public final class SupportPromptInstrumentedTest {
    private static final List<String> SUPPORT_WORDS = List.of("歡迎", "付費", "支持");
    private static final List<String> NINE_CANDIDATES =
            List.of("好", "豪", "號", "浩", "毫", "郝", "皓", "耗", "壕");

    @Test
    public void idleTouchPromptUsesLastThreeCellsAndHasNoSelectionAction() {
        onMain(() -> {
            for (KeyboardLayoutProfile profile : KeyboardLayoutProfile.available()) {
                for (BopomofoKeyboardView.Mode mode : List.of(
                        BopomofoKeyboardView.Mode.PORTRAIT, BopomofoKeyboardView.Mode.LANDSCAPE)) {
                    Fixture fixture = new Fixture(mode);
                    fixture.view.setLayoutProfile(profile);
                    fixture.state(List.of(), "", List.of(), true, true,
                            InputEngine.InputMode.BOPOMOFO, false);
                    RecordingCanvas canvas = fixture.draw();
                    for (int index = 0; index < SUPPORT_WORDS.size(); index++) {
                        DrawnText word = canvas.single(SUPPORT_WORDS.get(index));
                        int cells = fixture.view.compositionCellCount();
                        int slotIndex = cells - SUPPORT_WORDS.size() + index;
                        float expectedX;
                        if (profile.split) {
                            float width = fixture.view.getWidth();
                            float density = fixture.view.getResources().getDisplayMetrics().density;
                            var slot = KeyboardLayoutGeometry.splitStripSlots(cells + 1, width / density)
                                    .get(slotIndex);
                            expectedX = width * (slot.left() + slot.right()) / 2f;
                        } else {
                            expectedX = fixture.view.getWidth() * (slotIndex + 0.5f) / cells;
                        }
                        assertEquals(expectedX, word.x, 1f);
                        fixture.tap(word.x, word.y);
                    }
                    assertTrue(fixture.events.isEmpty());
                    // The key-plane rendering/hit-test smoke independently checks all
                    // declared actions; this test only owns the non-selectable prompt cells.
                }
            }
        });
    }

    @Test
    public void touchPromptHidesForEveryCompositionStateAndKeepsCandidateSelection() {
        onMain(() -> {
            Fixture fixture = new Fixture(BopomofoKeyboardView.Mode.PORTRAIT);
            fixture.state(List.of(), "ㄏ", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            fixture.assertNoSupportWords();
            fixture.state(List.of(), "", List.of("好"), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            fixture.assertNoSupportWords();
            fixture.state(NINE_CANDIDATES, "", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            RecordingCanvas candidates = fixture.draw();
            assertFalse(candidates.has("歡迎"));
            DrawnText firstCandidate = candidates.single("好");
            fixture.tap(firstCandidate.x, firstCandidate.y);
            assertEquals(List.of("candidate:0"), fixture.events);
            fixture.state(List.of(), "", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, true);
            fixture.assertNoSupportWords();
            for (InputEngine.InputMode mode : List.of(
                    InputEngine.InputMode.ENGLISH, InputEngine.InputMode.NUMBER)) {
                fixture.state(List.of(), "", List.of(), true, true, mode, false);
                fixture.assertNoSupportWords();
            }
            fixture.view.setChineseInputMethod(ChineseInputMethod.CANGJIE);
            fixture.state(List.of(), "", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            fixture.assertNoSupportWords();
            fixture.view.setChineseInputMethod(ChineseInputMethod.TRADITIONAL);
            fixture.state(List.of(), "", List.of(), false, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            RecordingCanvas traditional = fixture.draw();
            assertTrue(traditional.has("歡迎付費支持"));
            assertFalse(traditional.has("歡迎"));
        });
    }

    @Test
    public void hardwarePromptUsesLastCandidateCellsAndEligibilityChangeHidesItImmediately() {
        onMain(() -> {
            Fixture fixture = new Fixture(BopomofoKeyboardView.Mode.HARDWARE);
            fixture.state(List.of(), "ㄏ", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            RecordingCanvas canvas = fixture.draw();
            for (int index = 0; index < SUPPORT_WORDS.size(); index++) {
                DrawnText word = canvas.single(SUPPORT_WORDS.get(index));
                int cells = InputEngine.CANDIDATES_PER_PAGE + 3; // Emoji, mode and dismiss remain hardware controls.
                float position = InputEngine.CANDIDATES_PER_PAGE - SUPPORT_WORDS.size() + index + 0.5f;
                assertEquals(fixture.view.getWidth() * position / cells, word.x, 1f);
                fixture.tap(word.x, word.y);
            }
            assertTrue(fixture.events.isEmpty());
            assertTrue(canvas.has("☺"));
            assertTrue(canvas.has("ㄅ"));
            assertTrue(canvas.has("▼"));
            fixture.state(NINE_CANDIDATES, "ㄏㄠˇ", List.of(), true, true,
                    InputEngine.InputMode.BOPOMOFO, false);
            RecordingCanvas candidates = fixture.draw();
            assertFalse(candidates.has("歡迎"));
            DrawnText lastCandidate = candidates.single("壕");
            fixture.tap(lastCandidate.x, lastCandidate.y);
            assertEquals(List.of("candidate:8"), fixture.events);
            fixture.state(List.of(), "", List.of(), true, false,
                    InputEngine.InputMode.BOPOMOFO, false);
            fixture.assertNoSupportWords();
            fixture.view.setMode(BopomofoKeyboardView.Mode.PORTRAIT);
            fixture.assertNoSupportWords();
        });
    }

    @Test
    public void idleSmartModeHintHidesDuringInputAndReturnsWithoutMovingSupportCells() {
        onMain(() -> {
            for (KeyboardLayoutProfile profile : KeyboardLayoutProfile.available()) {
                for (BopomofoKeyboardView.Mode mode : List.of(
                        BopomofoKeyboardView.Mode.PORTRAIT, BopomofoKeyboardView.Mode.LANDSCAPE)) {
                    for (boolean grid : new boolean[]{false, true}) {
                        Fixture fixture = new Fixture(mode);
                        fixture.view.setLayoutProfile(profile);
                        fixture.view.setPhoneticState(grid, false, false);
                        for (boolean eligible : new boolean[]{false, true}) {
                            fixture.state(List.of(), "", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            RecordingCanvas idle = fixture.draw();
                            DrawnText hint = idle.single("標準");
                            DrawnText secondHint = idle.single("注音");
                            DrawnText firstKey = idle.single("ㄅ");
                            assertTrue(hint.x < secondHint.x);
                            for (DrawnText word : List.of(hint, secondHint)) {
                                assertTrue(word.y < firstKey.y);
                                var cell = idle.singleCapAt(word.x, word.y);
                                assertTrue(word.x - word.width / 2 >= cell.left);
                                assertTrue(word.x + word.width / 2 <= cell.right);
                                fixture.tap(word.x, word.y);
                            }
                            assertTrue(fixture.events.isEmpty());
                            assertFalse(idle.has("標準注音"));
                            assertFalse(idle.has("歡迎付費支持"));
                            if (profile.id.equals("standard") && mode == BopomofoKeyboardView.Mode.PORTRAIT && !grid) {
                                var bitmap = android.graphics.Bitmap.createBitmap(fixture.view.getWidth(),
                                        fixture.view.getHeight(), android.graphics.Bitmap.Config.ARGB_8888);
                                fixture.view.draw(new Canvas(bitmap));
                                var image = new java.io.File(fixture.view.getContext().getCacheDir(),
                                        eligible ? "idle-mode-after30.png" : "idle-mode-before30.png");
                                try (var stream = new java.io.FileOutputStream(image)) {
                                    assertTrue(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, stream));
                                } catch (java.io.IOException error) { throw new AssertionError(error); }
                                bitmap.recycle();
                            }
                            if (eligible) {
                                DrawnText welcome = idle.single("歡迎");
                                assertTrue(secondHint.x + secondHint.width / 2 < welcome.x - welcome.width / 2);
                                for (String word : SUPPORT_WORDS) idle.single(word);
                            } else {
                                for (String word : SUPPORT_WORDS) assertFalse(idle.has(word));
                            }

                            fixture.state(List.of(), "ㄑ", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            RecordingCanvas reading = fixture.draw();
                            assertFalse(reading.has("標準"));
                            assertFalse(reading.has("注音"));
                            assertEquals(firstKey.x, reading.single("ㄅ").x, 0f);
                            assertEquals(firstKey.y, reading.single("ㄅ").y, 0f);
                            fixture.state(List.of(), "", List.of("去"), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            assertFalse(fixture.draw().has("標準"));
                            assertFalse(fixture.draw().has("注音"));
                            fixture.state(NINE_CANDIDATES, "", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            assertFalse(fixture.draw().has("標準"));
                            assertFalse(fixture.draw().has("注音"));
                            fixture.state(List.of(), "", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, true);
                            assertFalse(fixture.draw().has("標準"));
                            assertFalse(fixture.draw().has("注音"));
                            fixture.view.setPhoneticState(grid, true, false);
                            fixture.state(List.of(), "", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            assertFalse(fixture.draw().has("標準"));
                            assertFalse(fixture.draw().has("注音"));
                            fixture.view.setPhoneticState(grid, false, false);
                            fixture.state(List.of(), "", List.of(), true, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            fixture.draw().single("標準");
                            fixture.draw().single("注音");
                        }
                    }
                }
            }
        });
    }

    @Test
    public void traditionalTableAndEnglishIdleLabelsRemainVisible() {
        onMain(() -> {
            for (KeyboardLayoutProfile profile : KeyboardLayoutProfile.available()) {
                for (BopomofoKeyboardView.Mode mode : List.of(
                        BopomofoKeyboardView.Mode.PORTRAIT, BopomofoKeyboardView.Mode.LANDSCAPE)) {
                    Fixture fixture = new Fixture(mode);
                    fixture.view.setLayoutProfile(profile);
                    for (ChineseInputMethod method : List.of(ChineseInputMethod.TRADITIONAL,
                            ChineseInputMethod.CANGJIE, ChineseInputMethod.SIMPLEX)) {
                        fixture.view.setChineseInputMethod(method);
                        String expected = switch (method) {
                            case TRADITIONAL -> "標準注音";
                            case CANGJIE -> "倉頡";
                            case SIMPLEX -> "簡易";
                            default -> throw new AssertionError(method);
                        };
                        for (boolean eligible : new boolean[]{false, true}) {
                            fixture.state(List.of(), "", List.of(), false, eligible,
                                    InputEngine.InputMode.BOPOMOFO, false);
                            fixture.draw().single(expected);
                            for (boolean shifted : new boolean[]{false, true}) {
                                fixture.view.setState(List.of(), "", false, List.of(), 0,
                                        InputEngine.InputMode.ENGLISH, shifted, false, false,
                                        eligible, 0, 0, -1, InputFieldPolicy.DEFAULT);
                                RecordingCanvas english = fixture.draw();
                                english.single(shifted ? "英文大寫" : "英文小寫");
                                assertFalse(english.has("歡迎付費支持"));
                                for (String word : SUPPORT_WORDS) assertFalse(english.has(word));
                            }
                        }
                    }
                }
            }
        });
    }

    private static void onMain(Runnable test) {
        InstrumentationRegistry.getInstrumentation().runOnMainSync(test);
    }

    private static final class Fixture implements BopomofoKeyboardView.Listener {
        final BopomofoKeyboardView view;
        final List<String> events = new ArrayList<>();

        Fixture(BopomofoKeyboardView.Mode mode) {
            Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
            view = new BopomofoKeyboardView(context);
            view.setMode(mode);
            view.setListener(this);
            view.setKeyPreviewEnabled(false);
        }

        void state(List<String> candidates, String reading, List<String> cells,
                   boolean smartMode, boolean eligible, InputEngine.InputMode inputMode,
                   boolean associated) {
            view.setAssociatedPhrasesVisible(associated);
            view.setState(candidates, reading, smartMode, cells, cells.size(), inputMode,
                    false, false, false, eligible, 0, candidates.isEmpty() ? 0 : 1,
                    candidates.isEmpty() ? -1 : 0, InputFieldPolicy.DEFAULT);
        }

        RecordingCanvas draw() {
            int width = view.getResources().getDisplayMetrics().widthPixels;
            view.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED));
            view.layout(0, 0, view.getMeasuredWidth(), view.getMeasuredHeight());
            RecordingCanvas canvas = new RecordingCanvas();
            view.draw(canvas);
            return canvas;
        }

        void assertNoSupportWords() {
            RecordingCanvas canvas = draw();
            for (String word : SUPPORT_WORDS) assertFalse(canvas.has(word));
        }

        void tap(float x, float y) {
            MotionEvent down = MotionEvent.obtain(0, 0, MotionEvent.ACTION_DOWN, x, y, 0);
            MotionEvent up = MotionEvent.obtain(0, 1, MotionEvent.ACTION_UP, x, y, 0);
            view.onTouchEvent(down);
            view.onTouchEvent(up);
            down.recycle();
            up.recycle();
        }

        @Override public void onPress() {}
        @Override public void onKey(String key) { events.add("key:" + key); }
        @Override public void onCandidate(int index) { events.add("candidate:" + index); }
        @Override public void onSmartCell(int index) { events.add("smart:" + index); }
        @Override public void onPage(int delta) { events.add("page:" + delta); }
    }

    private static final class DrawnText {
        final String text;
        final float x;
        final float y;
        final float width;
        DrawnText(String text, float x, float y, float width) {
            this.text = text;
            this.x = x;
            this.y = y;
            this.width = width;
        }
    }

    private static final class RecordingCanvas extends Canvas {
        final List<DrawnText> text = new ArrayList<>();
        final List<android.graphics.RectF> caps = new ArrayList<>();
        @Override public void drawRoundRect(android.graphics.RectF bounds, float rx, float ry, Paint paint) {
            caps.add(new android.graphics.RectF(bounds));
        }
        android.graphics.RectF singleCapAt(float x, float y) {
            var matches = new ArrayList<android.graphics.RectF>();
            for (var cap : caps) if (cap.contains(x, y)) matches.add(cap);
            assertEquals("One cell contains the mode word", 1, matches.size());
            return matches.get(0);
        }
        @Override public void drawText(String value, float x, float y, Paint paint) {
            text.add(new DrawnText(value, x, y, paint.measureText(value)));
        }
        boolean has(String value) {
            for (DrawnText drawn : text) if (drawn.text.equals(value)) return true;
            return false;
        }
        DrawnText single(String value) {
            List<DrawnText> matches = new ArrayList<>();
            for (DrawnText drawn : text) if (drawn.text.equals(value)) matches.add(drawn);
            assertEquals("draw count for " + value, 1, matches.size());
            return matches.get(0);
        }
    }
}
