package tw.chichi77.keykey.android;

import android.view.KeyEvent;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import java.util.HashSet;
import java.util.Set;
import org.junit.Test;

public final class XperiaProPhoneticKeyboardTest {
    private static String label(char key) {
        return BopomofoKeyboardLayout.STANDARD.symbolForKey(key);
    }

    @Test public void tappingShiftUsesTheRightSymbolOnceAndHoldingUsesItUntilRelease() {
        XperiaProPhoneticKeyboard keyboard = new XperiaProPhoneticKeyboard();
        assertEquals("ㄇ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, false)));
        keyboard.shiftDown();
        assertTrue(keyboard.shiftUp(false));
        assertEquals("ㄈ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, false)));
        assertEquals("ㄈ", label(keyboard.key(KeyEvent.KEYCODE_Z, 1, false)));
        assertEquals("ㄇ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, false)));

        keyboard.shiftDown();
        assertEquals("ㄈ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, true)));
        assertEquals("ㄌ", label(keyboard.key(KeyEvent.KEYCODE_X, 0, true)));
        assertTrue(keyboard.shiftUp(false));
        assertEquals("ㄋ", label(keyboard.key(KeyEvent.KEYCODE_X, 0, false)));
    }

    @Test public void unusedShiftDoesNotCarryPastAnotherKeyOrHostReset() {
        XperiaProPhoneticKeyboard keyboard = new XperiaProPhoneticKeyboard();
        keyboard.shiftDown();
        keyboard.shiftUp(false);
        assertEquals("ㄅ", label(keyboard.key(KeyEvent.KEYCODE_Q, 0, false)));
        assertEquals("ㄇ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, false)));
        keyboard.shiftDown();
        keyboard.shiftUp(false);
        keyboard.reset();
        assertEquals("ㄇ", label(keyboard.key(KeyEvent.KEYCODE_Z, 0, false)));
    }

    @Test public void rightAndLowerPhoneticKeysFollowTheObservedKeycodes() {
        assertEquals("ㄜ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_GRAVE, false)));
        assertEquals("ㄝ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_GRAVE, true)));
        assertEquals("ㄤ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_AT, false)));
        assertEquals("ㄥ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_AT, true)));
        assertEquals("ㄦ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_PERIOD, false)));
        assertEquals("ㄦ", label(XperiaProPhoneticKeyboard.standardKey(KeyEvent.KEYCODE_PERIOD, true)));
    }

    @Test public void theSlideOutKeysCoverEveryPhoneticSymbolAndTone() {
        Set<Character> keys = new HashSet<>();
        int doubles = 0;
        for (int code = 0; code < 128; code++) {
            char left = XperiaProPhoneticKeyboard.standardKey(code, false);
            char right = XperiaProPhoneticKeyboard.standardKey(code, true);
            if (left != 0) assertTrue(keys.add(left));
            if (right != left) {
                assertTrue(keys.add(right));
                doubles++;
            }
        }
        assertEquals(41, keys.size());
        assertEquals(11, doubles);
    }
}
