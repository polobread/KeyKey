package tw.chichi77.keykey.android;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import android.view.KeyEvent;

import org.junit.Test;

public final class HardwareShortcutTest {
    @Test
    public void keypadSelectionRequiresOptInNumLockAndSupportedBindings() {
        for (int i = 0; i < 9; ++i) {
            int key = KeyEvent.KEYCODE_NUMPAD_1 + i;
            for (var method : new ChineseInputMethod[]{ChineseInputMethod.TRADITIONAL, ChineseInputMethod.CANGJIE, ChineseInputMethod.SIMPLEX}) {
                assertEquals(i, HardwareShortcut.keypadCandidateIndex(true, method, "asdfghjk", true, key));
                assertEquals(-1, HardwareShortcut.keypadCandidateIndex(false, method, "12345678", true, key));
                assertEquals(-1, HardwareShortcut.keypadCandidateIndex(true, method, "12345678", false, key));
            }
            assertEquals(i < 8 ? i : -1, HardwareShortcut.keypadCandidateIndex(true, ChineseInputMethod.SMART, "12345678", true, key));
            assertEquals(-1, HardwareShortcut.keypadCandidateIndex(false, ChineseInputMethod.SMART, "12345678", true, key));
            assertEquals(-1, HardwareShortcut.keypadCandidateIndex(true, ChineseInputMethod.SMART, "12345678", false, key));
            for (String keys : new String[]{"asdfghjk", "asdfzxcv"})
                assertEquals(-1, HardwareShortcut.keypadCandidateIndex(true, ChineseInputMethod.SMART, keys, true, key));
        }
        assertEquals(-1, HardwareShortcut.keypadCandidateIndex(true, ChineseInputMethod.SMART, "12345678", true, KeyEvent.KEYCODE_1));
        assertEquals(-1, HardwareShortcut.keypadCandidateIndex(true, ChineseInputMethod.SMART, "12345678", true, KeyEvent.KEYCODE_NUMPAD_0));
    }

    @Test
    public void widthToggleAcceptsEitherShiftSideAndNoOtherModifier() {
        assertTrue(HardwareShortcut.isWidthToggle(KeyEvent.KEYCODE_SPACE,
                KeyEvent.META_SHIFT_LEFT_ON));
        assertTrue(HardwareShortcut.isWidthToggle(KeyEvent.KEYCODE_SPACE,
                KeyEvent.META_SHIFT_RIGHT_ON));
        assertFalse(HardwareShortcut.isWidthToggle(KeyEvent.KEYCODE_SPACE,
                KeyEvent.META_SHIFT_LEFT_ON | KeyEvent.META_CTRL_LEFT_ON));
        assertFalse(HardwareShortcut.isWidthToggle(KeyEvent.KEYCODE_A,
                KeyEvent.META_SHIFT_LEFT_ON));
    }

    @Test
    public void controlShortcutsAcceptEitherControlSideButRejectShift() {
        assertTrue(HardwareShortcut.isControlShortcut(KeyEvent.KEYCODE_SPACE,
                KeyEvent.META_CTRL_LEFT_ON));
        assertTrue(HardwareShortcut.isControlShortcut(KeyEvent.KEYCODE_PERIOD,
                KeyEvent.META_CTRL_RIGHT_ON));
        assertFalse(HardwareShortcut.isControlShortcut(KeyEvent.KEYCODE_SPACE,
                KeyEvent.META_CTRL_LEFT_ON | KeyEvent.META_SHIFT_LEFT_ON));
        assertFalse(HardwareShortcut.isControlShortcut(KeyEvent.KEYCODE_A,
                KeyEvent.META_CTRL_LEFT_ON));
    }
}
