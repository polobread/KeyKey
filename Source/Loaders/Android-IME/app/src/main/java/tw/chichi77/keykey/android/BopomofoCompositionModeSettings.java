package tw.chichi77.keykey.android;

import android.content.Context;
import android.content.SharedPreferences;

final class BopomofoCompositionModeSettings {
    static final String KEY_MODE = "bopomofo_composition_mode";
    static final String KEY_BIGRAM_ENABLED = "smart_bigram_enabled";
    static final String KEY_SPACE_SELECTS_CANDIDATES = "smart_space_selects_candidates";
    static final String KEY_OMIT_TONE = "smart_omit_tone";
    private static final String SMART = "smart";
    private static final String TRADITIONAL = "traditional";

    private BopomofoCompositionModeSettings() {}

    static BopomofoCompositionMode mode(Context context) {
        return modeFromValue(preferences(context).getString(KEY_MODE, SMART));
    }

    static void setMode(Context context, BopomofoCompositionMode mode) {
        preferences(context).edit().putString(KEY_MODE, valueForMode(mode)).apply();
    }

    static boolean spaceSelectsCandidates(Context context) { return spaceSelectsCandidates(context, true); }
    static boolean spaceSelectsCandidates(Context context, boolean virtual) {
        return KeyboardSettingsProfile.preferences(context).getBoolean(KeyboardSettingsProfile.key(virtual, KEY_SPACE_SELECTS_CANDIDATES), false);
    }

    static void setSpaceSelectsCandidates(Context context, boolean enabled) { setSpaceSelectsCandidates(context, enabled, true); }
    static void setSpaceSelectsCandidates(Context context, boolean enabled, boolean virtual) {
        KeyboardSettingsProfile.preferences(context).edit().putBoolean(KeyboardSettingsProfile.key(virtual, KEY_SPACE_SELECTS_CANDIDATES), enabled).apply();
    }

    static boolean omitTone(Context context) { return omitTone(context, true); }
    static boolean omitTone(Context context, boolean virtual) {
        return KeyboardSettingsProfile.preferences(context).getBoolean(KeyboardSettingsProfile.key(virtual, KEY_OMIT_TONE), false);
    }

    static void setOmitTone(Context context, boolean enabled) { setOmitTone(context, enabled, true); }
    static void setOmitTone(Context context, boolean enabled, boolean virtual) {
        KeyboardSettingsProfile.preferences(context).edit().putBoolean(KeyboardSettingsProfile.key(virtual, KEY_OMIT_TONE), enabled).apply();
    }

    static boolean bigramEnabled(Context context) { return bigramEnabled(context, true); }
    static boolean bigramEnabled(Context context, boolean virtual) {
        // This isolated build packages only the Unigram model. Keep the
        // saved preference available if a full-model APK is installed again.
        return false;
    }

    static void setBigramEnabled(Context context, boolean enabled) { setBigramEnabled(context, enabled, true); }
    static void setBigramEnabled(Context context, boolean enabled, boolean virtual) {
        KeyboardSettingsProfile.preferences(context).edit().putBoolean(KeyboardSettingsProfile.key(virtual, KEY_BIGRAM_ENABLED), enabled).apply();
    }

    static BopomofoCompositionMode modeFromValue(String value) {
        return TRADITIONAL.equals(value)
                ? BopomofoCompositionMode.TRADITIONAL : BopomofoCompositionMode.SMART;
    }

    static String valueForMode(BopomofoCompositionMode mode) {
        return mode == BopomofoCompositionMode.TRADITIONAL ? TRADITIONAL : SMART;
    }

    static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences(CandidateWindowSettings.PREFERENCES_NAME,
                Context.MODE_PRIVATE);
    }
}
