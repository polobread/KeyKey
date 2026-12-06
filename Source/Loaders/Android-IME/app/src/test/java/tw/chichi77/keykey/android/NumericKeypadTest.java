package tw.chichi77.keykey.android;

import static org.junit.Assert.*;
import org.junit.Test;

public final class NumericKeypadTest {
    @Test public void optionalPagesCycleWithoutConsumingTextAndResetOnModeChange() {
        var state = new NumericKeypad();
        assertFalse(state.handle("SYMBOL", InputEngine.InputMode.NUMBER));
        state.configure(true, false);
        assertTrue(state.showsKeypad(InputEngine.InputMode.NUMBER));
        for (int page : new int[] {1, 2, 0}) {
            assertTrue(state.handle("SYMBOL", InputEngine.InputMode.NUMBER));
            assertEquals(page, state.page);
        }
        state.handle("SYMBOL", InputEngine.InputMode.NUMBER);
        state.handle("SHIFT", InputEngine.InputMode.NUMBER);
        assertEquals(2, state.page);
        state.handle("SHIFT", InputEngine.InputMode.NUMBER);
        assertEquals(1, state.page);
        assertFalse(state.handle("1", InputEngine.InputMode.NUMBER));
        assertFalse(state.handle("SYMBOL", InputEngine.InputMode.BOPOMOFO));
        state.synchronize(InputEngine.InputMode.ENGLISH);
        assertEquals(0, state.page);
        state.configure(false, true);
        assertFalse(state.showsKeypad(InputEngine.InputMode.NUMBER));
    }

    @Test public void controlsDigitsAndSpanningKeysMatchApprovedLayoutWithoutOverlap() {
        for (float width : new float[] {320, 430, 844}) for (float height : new float[] {160, 330})
            for (boolean computer : new boolean[] {false, true}) {
                var keys = NumericKeypad.keys(width, height, 3, computer);
                var one = keys.stream().filter(key -> key.action().equals("1")).findFirst().orElseThrow();
                float cell = one.right() - one.left(), row = one.bottom() - one.top();
                for (var key : keys.subList(0, 6)) {
                    assertEquals(cell, key.right() - key.left(), .001f);
                    assertEquals(row, key.bottom() - key.top(), .001f);
                }
                var zero = keys.stream().filter(key -> key.action().equals("0")).findFirst().orElseThrow();
                assertEquals(cell * 2 + 3, zero.right() - zero.left(), .001f);
                for (String action : new String[] {"+", "ENTER"}) {
                    var key = keys.stream().filter(item -> item.action().equals(action)).findFirst().orElseThrow();
                    assertEquals(row * 2 + 3, key.bottom() - key.top(), .001f);
                }
                var first = keys.stream().filter(key -> key.action().equals(computer ? "7" : "1")).findFirst().orElseThrow();
                assertEquals(0, first.top(), .001f);
                assertEquals(cell / 2, keys.get(9).left() - keys.get(1).right(), .001f);
                for (int i = 0; i < keys.size(); i++) {
                    var key = keys.get(i);
                    assertTrue(key.left() >= 0 && key.top() >= 0);
                    assertTrue(key.right() <= width + .001f && key.bottom() <= height + .001f);
                    for (var other : keys.subList(i + 1, keys.size())) {
                        assertFalse(key.left() < other.right() && other.left() < key.right()
                                && key.top() < other.bottom() && other.top() < key.bottom());
                    }
                }
            }
    }
}
