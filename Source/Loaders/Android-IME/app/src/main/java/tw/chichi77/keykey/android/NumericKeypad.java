package tw.chichi77.keykey.android;

import java.util.ArrayList;
import java.util.List;

/** Touch-only presentation state and shared drawing/hit-test slots. */
final class NumericKeypad {
    boolean enabled;
    boolean computer = true;
    int page;

    void configure(boolean enabled, boolean computer) {
        if (this.enabled != enabled || this.computer != computer) page = 0;
        this.enabled = enabled;
        this.computer = computer;
    }
    void synchronize(InputEngine.InputMode mode) {
        if (mode != InputEngine.InputMode.NUMBER) page = 0;
    }
    boolean showsKeypad(InputEngine.InputMode mode) {
        return enabled && mode == InputEngine.InputMode.NUMBER && page == 0;
    }
    boolean handle(String key, InputEngine.InputMode mode) {
        if (!enabled || mode != InputEngine.InputMode.NUMBER
                || (!key.equals("SYMBOL") && !key.equals("SHIFT"))) return false;
        page = key.equals("SYMBOL") ? (page + 1) % 3 : page == 1 ? 2 : 1;
        return true;
    }
    record Key(String action, float left, float top, float right, float bottom) {}
    static List<Key> keys(float width, float height, float spacing, boolean computer) {
        if (width <= spacing * 5 || height <= spacing * 3) return List.of();
        float cell = (width - spacing * 5) / 7.5f;
        float row = (height - spacing * 3) / 4;
        float pitch = cell + spacing;
        float start = cell * 2.5f + spacing;
        var keys = new ArrayList<Key>();
        String[][] controls = {{"BACKSPACE", "*"}, {"SPACE", "#"}, {"SYMBOL", "SETTINGS"}};
        for (int r = 0; r < controls.length; r++)
            for (int c = 0; c < controls[r].length; c++)
                add(keys, controls[r][c], c * pitch, r * (row + spacing), cell, row);
        float small = (2 * cell - spacing) / 3;
        String[] bottom = {"GLOBE", "MODE", "DISMISS"};
        for (int c = 0; c < bottom.length; c++)
            add(keys, bottom[c], c * (small + spacing), 3 * (row + spacing), small, row);
        String[] operators = {"=", "/", "*", "-"};
        for (int r = 0; r < operators.length; r++)
            add(keys, operators[r], start, r * (row + spacing), cell, row);
        String[][] digits = computer ? new String[][] {{"7", "8", "9"}, {"4", "5", "6"}, {"1", "2", "3"}}
                : new String[][] {{"1", "2", "3"}, {"4", "5", "6"}, {"7", "8", "9"}};
        for (int r = 0; r < digits.length; r++)
            for (int c = 0; c < digits[r].length; c++)
                add(keys, digits[r][c], start + (c + 1) * pitch, r * (row + spacing), cell, row);
        add(keys, "0", start + pitch, 3 * (row + spacing), cell * 2 + spacing, row);
        add(keys, ".", start + pitch * 3, 3 * (row + spacing), cell, row);
        add(keys, "+", start + pitch * 4, 0, cell, row * 2 + spacing);
        add(keys, "ENTER", start + pitch * 4, 2 * (row + spacing), cell, row * 2 + spacing);
        return List.copyOf(keys);
    }
    private static void add(List<Key> keys, String action, float x, float y, float width, float height) {
        keys.add(new Key(action, x, y, x + width, y + height));
    }
}
