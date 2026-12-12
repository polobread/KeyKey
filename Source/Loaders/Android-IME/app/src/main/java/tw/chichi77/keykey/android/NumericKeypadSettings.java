package tw.chichi77.keykey.android;
import android.content.Context;

/** Only numeric-page choices; never reads or writes traditional layout preferences. */
final class NumericKeypadSettings {
    static final String KEY_ENABLED = "numeric_keypad_enabled";
    static final String KEY_COMPUTER = "computer_numeric_keypad";
    static boolean enabled(Context context) { return CandidateWindowSettings.preferences(context).getBoolean(KEY_ENABLED, false); }
    static boolean computer(Context context) { return CandidateWindowSettings.preferences(context).getBoolean(KEY_COMPUTER, false); }
    static void setEnabled(Context context, boolean enabled) { CandidateWindowSettings.preferences(context).edit().putBoolean(KEY_ENABLED, enabled).apply(); }
    static void setComputer(Context context, boolean computer) { CandidateWindowSettings.preferences(context).edit().putBoolean(KEY_COMPUTER, computer).apply(); }
    static boolean isSettingKey(String key) { return KEY_ENABLED.equals(key) || KEY_COMPUTER.equals(key); }
    private NumericKeypadSettings() {}
}
