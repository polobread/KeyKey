package tw.chichi77.keykey.android;

import android.view.KeyEvent;

/** The Taiwanese MK16i slide-out keyboard has two phonetics on eleven keys. */
final class XperiaProPhoneticKeyboard {
    private boolean shiftHeld;
    private boolean shiftUsed;
    private boolean shiftOnce;
    private int lastKey = KeyEvent.KEYCODE_UNKNOWN;
    private boolean lastKeyShifted;

    void shiftDown() {
        shiftHeld = true;
        shiftUsed = false;
    }

    boolean shiftUp(boolean canceled) {
        if (!shiftHeld) return false;
        if (canceled) shiftOnce = false;
        else if (!shiftUsed) shiftOnce = !shiftOnce;
        shiftHeld = false;
        return true;
    }

    char key(int keyCode, int repeat, boolean eventShift) {
        if (repeat == 0 || keyCode != lastKey) {
            lastKey = keyCode;
            lastKeyShifted = eventShift || shiftHeld || shiftOnce;
            shiftOnce = false;
        }
        if (shiftHeld) shiftUsed = true;
        return standardKey(keyCode, lastKeyShifted);
    }

    void reset() {
        shiftHeld = shiftUsed = shiftOnce = lastKeyShifted = false;
        lastKey = KeyEvent.KEYCODE_UNKNOWN;
    }

    static char standardKey(int keyCode, boolean shifted) {
        String symbols = switch (keyCode) {
            case KeyEvent.KEYCODE_Q -> "ㄅ";
            case KeyEvent.KEYCODE_W -> "ㄉ";
            case KeyEvent.KEYCODE_E -> "ˇ";
            case KeyEvent.KEYCODE_R -> "ˋ";
            case KeyEvent.KEYCODE_T -> "ㄓ";
            case KeyEvent.KEYCODE_Y -> "ˊ";
            case KeyEvent.KEYCODE_U -> "˙";
            case KeyEvent.KEYCODE_I -> "ㄚ";
            case KeyEvent.KEYCODE_O -> "ㄞ";
            case KeyEvent.KEYCODE_P -> "ㄢㄣ";

            case KeyEvent.KEYCODE_A -> "ㄆ";
            case KeyEvent.KEYCODE_S -> "ㄊ";
            case KeyEvent.KEYCODE_D -> "ㄍ";
            case KeyEvent.KEYCODE_F -> "ㄐ";
            case KeyEvent.KEYCODE_G -> "ㄔ";
            case KeyEvent.KEYCODE_H -> "ㄗ";
            case KeyEvent.KEYCODE_J -> "ㄧ";
            case KeyEvent.KEYCODE_K -> "ㄛ";
            case KeyEvent.KEYCODE_L -> "ㄟ";
            case KeyEvent.KEYCODE_APOSTROPHE -> "ㄠㄡ";

            case KeyEvent.KEYCODE_Z -> "ㄇㄈ";
            case KeyEvent.KEYCODE_X -> "ㄋㄌ";
            case KeyEvent.KEYCODE_C -> "ㄎㄏ";
            case KeyEvent.KEYCODE_V -> "ㄑㄒ";
            case KeyEvent.KEYCODE_B -> "ㄕㄖ";
            case KeyEvent.KEYCODE_N -> "ㄘㄙ";
            case KeyEvent.KEYCODE_M -> "ㄨㄩ";
            // Keycodes below follow the MK16i's observed physical positions.
            case KeyEvent.KEYCODE_GRAVE -> "ㄜㄝ";
            case KeyEvent.KEYCODE_AT -> "ㄤㄥ";
            case KeyEvent.KEYCODE_PERIOD -> "ㄦ";
            default -> "";
        };
        return symbols.isEmpty() ? 0 : BopomofoKeyboardLayout.standardKeyForSymbol(
                symbols.charAt(shifted && symbols.length() == 2 ? 1 : 0));
    }
}
