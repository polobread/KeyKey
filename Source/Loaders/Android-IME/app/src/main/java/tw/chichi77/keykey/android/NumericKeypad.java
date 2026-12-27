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
    void startEnglishPages() {
        page = enabled ? 0 : 1;
    }
    boolean advanceEnglishPages(boolean shifted) {
        if (enabled && page == 0) page = 1;
        else if (!shifted) page = 2;
        else page = enabled ? 0 : 1;
        return shifted != (page == 2);
    }
    boolean cycle(boolean shifted) {
        if (page == 0) { page = 1; return shifted; }
        if (!shifted) { page = 2; return true; }
        page = 0;
        return false;
    }
    record Key(String action, float left, float top, float right, float bottom) {}
    static List<Key> keys(float width, float height, float spacing, boolean computer,
                          boolean shifted, float systemKeyLeft) {
        float cell = (systemKeyLeft - spacing * 10) / 10;
        float row = (height - spacing * 3) / 4;
        if (cell <= 0 || row <= 0 || systemKeyLeft >= width) return List.of();
        String[][] digits = computer ? new String[][] {{"7", "8", "9"}, {"4", "5", "6"}, {"1", "2", "3"}}
                : new String[][] {{"1", "2", "3"}, {"4", "5", "6"}, {"7", "8", "9"}};
        String[][] left = shifted ? new String[][] {{"&", "|"}, {"{", "}"}, {";", "^"}, {"\"", "'"}}
                : new String[][] {{"(", ")"}, {"<", ">"}, {":", "?"}, {"~", "!"}};
        String[] right = shifted ? new String[] {"\\", "@", "_"} : new String[] {"$", "#", "%"};
        String[] operators = {"/", "*", "-", "+"};
        var keys = new ArrayList<Key>();
        for (int r = 0; r < 4; r++) {
            var actions = new ArrayList<String>(List.of(left[r]));
            actions.addAll(r < 3 ? List.of(digits[r]) : (computer ? List.of("0", ".", "=") : List.of(".", "0", "=")));
            actions.add(operators[r]);
            if (r < 3) actions.add(right[r]);
            for (int c = 0; c < actions.size(); c++) {
                int column = c < 2 ? c : 2 + (c - 2) * 2;
                int columns = c >= 2 && c <= 5 ? 2 : 1;
                float x = column * (cell + spacing);
                float w = c == 6 ? width - systemKeyLeft : cell * columns + spacing * (columns - 1);
                keys.add(new Key(actions.get(c), x, r * (row + spacing), x + w, r * (row + spacing) + row));
            }
        }
        return List.copyOf(keys);
    }
    /** Separate split-page slots; neither controls nor traditional layouts are changed. */
    static List<Key> splitKeys(float width, float height, float spacing, boolean computer,
                               boolean shifted, float centreGap) {
        float half = (width - centreGap) / 2;
        float cell = (half - spacing * 5) / 6;
        float row = (height - spacing * 3) / 4;
        if (cell <= 0 || row <= 0) return List.of();
        String[][] digits = computer ? new String[][] {{"7", "8", "9"}, {"4", "5", "6"}, {"1", "2", "3"}}
                : new String[][] {{"1", "2", "3"}, {"4", "5", "6"}, {"7", "8", "9"}};
        String[][] symbols = shifted ? new String[][] {{"&", "|"}, {"{", "}"}, {";", "^"}, {"\"", "'"}}
                : new String[][] {{"(", ")"}, {"<", ">"}, {":", "?"}, {"~", "!"}};
        String[] edge = shifted ? new String[] {"\\", "@", "_"} : new String[] {"$", "#", "%"};
        String[] punctuation = {"，", "。", "、", "？"};
        String[] operators = {"/", "*", "-", "+"};
        int[] columns = {0, 2, 4, 6, 7, 8, 9, 11};
        var keys = new ArrayList<Key>();
        for (int r = 0; r < 4; r++) {
            var actions = new ArrayList<String>(r < 3 ? List.of(digits[r]) : (computer ? List.of("0", ".", "=") : List.of(".", "0", "=")));
            actions.add(punctuation[r]); actions.addAll(List.of(symbols[r])); actions.add(operators[r]);
            if (r < 3) actions.add(edge[r]);
            for (int c = 0; c < actions.size(); c++) {
                int column = columns[c];
                int span = c < 3 || c == 6 ? 2 : 1;
                float x = column < 6 ? column * (cell + spacing)
                        : half + centreGap + (column - 6) * (cell + spacing);
                float w = cell * span + spacing * (span - 1);
                float y = r * (row + spacing);
                keys.add(new Key(actions.get(c), x, y, x + w, y + row));
            }
        }
        return List.copyOf(keys);
    }

}
