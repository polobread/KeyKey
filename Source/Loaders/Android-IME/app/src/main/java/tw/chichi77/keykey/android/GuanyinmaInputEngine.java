package tw.chichi77.keykey.android;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.function.Predicate;

/** JNI ownership and native FE adaptation; all core algorithms stay in Rust. */
final class GuanyinmaInputEngine implements InputEngine {
    private static final int PAGE_SIZE = InputEngine.CANDIDATES_PER_PAGE;
    private final String modelPath;
    private final String userDatabasePath;
    private final boolean primeSmartMandarin;
    private GuanyinmaNative nativeSession;
    private JSONObject snapshot;
    private Predicate<String> candidateFilter;
    private AssociatedPhraseDictionary associated = AssociatedPhraseDictionary.empty();
    private TableInputOptions options;
    private BopomofoKeyboardLayout layout;
    private InputEngine.InputMode mode = InputEngine.InputMode.BOPOMOFO;
    private EnumSet<InputEngine.InputMode> allowedModes = EnumSet.allOf(InputEngine.InputMode.class);
    private boolean shifted, temporaryEnglish, hardwareFullWidth, hardwareSmartEditing, hardwareTouchSmartEditing;
    private boolean useBigrams = true, spaceSelects, touchPhoneticGrid;
    private HardwareSmartSettings.Options hardwareOptions = HardwareSmartSettings.Options.defaults();
    private enum Overlay { NONE, SYMBOLS, ASSOCIATED }
    private Overlay overlay = Overlay.NONE;
    private List<String> overlayCandidates = List.of();
    private int overlayPage, overlayHighlight;
    private String lastError;
    private String hardwareSelectionKeys = "12345678";
    private final java.util.Map<String, String> readingLabels = new java.util.HashMap<>();
    private long failureEpoch;

    GuanyinmaInputEngine(String modelPath, String userDatabasePath, ChineseInputMethod method,
            BopomofoKeyboardLayout layout, TableInputOptions options, boolean spaceSelects,
            boolean useBigrams, boolean hardwareSmartEditing, Predicate<String> filter) {
        this(modelPath, userDatabasePath, method, layout, options, spaceSelects, useBigrams,
                hardwareSmartEditing, false, filter);
    }

    GuanyinmaInputEngine(String modelPath, String userDatabasePath, ChineseInputMethod method,
            BopomofoKeyboardLayout layout, TableInputOptions options, boolean spaceSelects,
            boolean useBigrams, boolean hardwareSmartEditing, boolean primeSmartMandarin, Predicate<String> filter) {
        this.modelPath = modelPath; this.userDatabasePath = userDatabasePath;
        this.primeSmartMandarin = primeSmartMandarin;
        this.layout = layout; this.options = InputEngine.copyOptions(options);
        this.spaceSelects = spaceSelects; this.useBigrams = useBigrams;
        this.hardwareSmartEditing = hardwareSmartEditing;
        this.candidateFilter = filter == null ? text -> true : filter;
        GuanyinmaNative opened = GuanyinmaNative.open(modelPath, configuration(method).toString(), candidateFilter);
        try { snapshot = parseSnapshot(opened.snapshot()); nativeSession = opened; }
        catch (RuntimeException | LinkageError error) { opened.close(); throw error; }
    }
    GuanyinmaInputEngine(String modelPath, String userDatabasePath, Predicate<String> filter) {
        this(modelPath, userDatabasePath, ChineseInputMethod.SMART, BopomofoKeyboardLayout.STANDARD,
                new TableInputOptions(ChineseInputMethod.CANGJIE), false, true, false, filter);
    }
    private static JSONObject object(Object... values) {
        try {
            JSONObject result = new JSONObject();
            for (int i = 0; i < values.length; i += 2) result.put((String) values[i], values[i + 1]);
            return result;
        } catch (JSONException error) { throw new IllegalArgumentException("Invalid Guanyinma operation", error); }
    }
    private static String methodName(ChineseInputMethod method) { return method.name().toLowerCase(Locale.ROOT); }
    private JSONObject smartOptions() {
        return object("use_bigrams", useBigrams, "space_opens_candidates", spaceSelects,
            "omit_tone", hardwareSmartEditing && hardwareOptions.omitTone(),
            "candidate_cursor_at_end", hardwareSmartEditing && hardwareOptions.cursorAtEnd(),
            "clear_composing_with_escape", hardwareSmartEditing && hardwareOptions.clearEscape(),
            "shift_always_uppercase", hardwareSmartEditing && hardwareOptions.shiftUpper(),
            "max_completed_syllables", hardwareSmartEditing ? hardwareOptions.maxSyllables()
                    : touchPhoneticGrid && !hardwareTouchSmartEditing ? 12 : 10,
            "shift_at_limit", !hardwareSmartEditing,
            "selection_returns_to_end", !hardwareSmartEditing || hardwareOptions.returnsToEnd(),
            "candidate_selection_keys", hardwareSmartEditing || hardwareTouchSmartEditing ? hardwareSelectionKeys : "123456789");
    }
    private JSONObject behaviorOptions() {
        return object("ignore_caps_lock_in_chinese", hardwareSmartEditing && hardwareOptions.ignoreCaps(),
                "literal_keypad", true);
    }
    String hardwareSelectionKeys() { return hardwareSelectionKeys; }
    void setHardwareSelectionKeys(String value) {
        if (value.equals(hardwareSelectionKeys)) return;
        if (hasComposition()) return; // Settings adopt at the same quiet boundary as hardware options.
        String previous = hardwareSelectionKeys;
        hardwareSelectionKeys = value;
        operate(object("type", "set_smart_options", "options", smartOptions()));
        if (lastError != null) hardwareSelectionKeys = previous;
    }
    void setHardwareOptions(HardwareSmartSettings.Options value) {
        if (value.equals(hardwareOptions)) return;
        if (hasComposition()) { lastError = "請先完成組字後再變更實體鍵盤設定。"; return; }
        HardwareSmartSettings.Options old = hardwareOptions;
        hardwareOptions = value;
        try {
            apply(object("type", "set_smart_options", "options", smartOptions()));
            apply(object("type", "set_behaviors", "behaviors", behaviorOptions()));
        } catch (RuntimeException error) { hardwareOptions = old; lastError = diagnostic(error); }
    }
    private JSONObject learningOptions() {
        return object("user_phrases", true, "candidate_overrides", true, "bigrams", useBigrams, "table_learning", true);
    }
    private static JSONObject tableOptionsJSON(TableInputOptions value) {
        return object("realtime", value.composeWhileTyping, "prefix", value.prefixCandidates,
            "clear_on_error", value.clearOnError, "query_at_maximum", value.queryAtMaximum,
            "learn_selection", value.dynamicFrequency,
            "punctuation", value.punctuation == 1 ? "mixed" : value.punctuation == 2 ? "half" : "original");
    }
    private JSONObject configuration(ChineseInputMethod method) {
        return object("method", methodName(method), "profile", hardwareSmartEditing ? "desktop" : "touch",
            "layout", layout.coreValue, "user_database", userDatabasePath,
            "prime_smart_mandarin", primeSmartMandarin,
            "traditional_selection_keys", "123456789", "table_selection_keys", "123456789",
            "smart", smartOptions(), "learning", learningOptions(), "behaviors", behaviorOptions(),
            "cangjie", tableOptionsJSON(method == ChineseInputMethod.CANGJIE ? options : new TableInputOptions(ChineseInputMethod.CANGJIE)),
            "simplex", tableOptionsJSON(method == ChineseInputMethod.SIMPLEX ? options : new TableInputOptions(ChineseInputMethod.SIMPLEX)));
    }
    private static JSONObject parseSnapshot(String json) {
        try {
            JSONObject parsed = new JSONObject(json);
            if (parsed.getInt("schema_version") != 1 || !parsed.getString("kind").equals("session")) {
                throw new IllegalStateException("Unsupported Guanyinma session snapshot");
            }
            parsed.getJSONObject("effects"); parsed.getJSONArray("candidates"); parsed.getJSONArray("readings");
            parsed.getString("visible_text"); parsed.getString("composition");
            return parsed;
        } catch (JSONException error) { throw new IllegalStateException("Invalid Guanyinma snapshot", error); }
    }
    private String text(String key) {
        try { return snapshot.getString(key); }
        catch (JSONException error) { throw new IllegalStateException("Missing Guanyinma " + key, error); }
    }
    private int number(String key) {
        try { return snapshot.getInt(key); }
        catch (JSONException error) { throw new IllegalStateException("Missing Guanyinma " + key, error); }
    }
    private JSONArray array(String key) {
        try { return snapshot.getJSONArray(key); }
        catch (JSONException error) { throw new IllegalStateException("Missing Guanyinma " + key, error); }
    }
    private static List<String> strings(JSONArray values) {
        try {
            List<String> result = new ArrayList<>(values.length());
            for (int i = 0; i < values.length(); ++i) result.add(values.getString(i));
            return List.copyOf(result);
        } catch (JSONException error) { throw new IllegalStateException("Invalid Guanyinma strings", error); }
    }
    private InputEngine.Result apply(JSONObject operation) {
        JSONObject next = parseSnapshot(nativeSession.apply(operation.toString()));
        try {
            JSONObject effects = next.getJSONObject("effects");
            InputEngine.Result result = new InputEngine.Result(effects.getString("commit"),
                    effects.getBoolean("delete_backward"), effects.getBoolean("send_return"), effects.getBoolean("discard_composition"));
            snapshot = next; lastError = null; return result;
        } catch (JSONException error) { throw new IllegalStateException("Invalid Guanyinma effects", error); }
    }
    private InputEngine.Result operate(JSONObject operation) {
        try { return apply(operation); }
        catch (RuntimeException error) { failureEpoch++; lastError = diagnostic(error); return InputEngine.Result.update(); }
    }
    private static String diagnostic(Throwable error) {
        String message = error.getMessage(); return message == null || message.isEmpty() ? error.getClass().getSimpleName() : message;
    }
    String lastError() { return lastError; }
    String snapshotJSON() { return snapshot.toString(); }
    private InputEngine.Result key(String value) { return operate(object("type", "key", "key", value)); }
    private void clearOverlay() { overlay = Overlay.NONE; overlayCandidates = List.of(); overlayPage = overlayHighlight = 0; }
    private List<String> visible(List<String> values) {
        List<String> result = new ArrayList<>();
        for (String value : values) if (candidateFilter.test(value)) result.add(value);
        return List.copyOf(result);
    }
    private InputEngine.Result offerAssociated(InputEngine.Result result) {
        if (!hasComposition() && result.committedText().codePointCount(0, result.committedText().length()) == 1) {
            List<String> values = visible(associated.candidates(result.committedText()));
            if (!values.isEmpty()) { overlay = Overlay.ASSOCIATED; overlayCandidates = values; overlayPage = overlayHighlight = 0; }
        }
        return result;
    }
    private InputEngine.Result direct(String value) {
        InputEngine.Result finished = finishCompositionForInputHandoff();
        if (lastError != null) return finished;
        InputEngine.Result literal = operate(object("type", "direct_text", "text", value));
        return new InputEngine.Result(finished.committedText() + literal.committedText(),
                literal.deleteBeforeCursor(), literal.sendEnter(), literal.discardComposingText());
    }
    private InputEngine.Result width(InputEngine.Result result) {
        return !hardwareFullWidth || result.committedText().isEmpty() ? result : new InputEngine.Result(
                InputEngine.toFullWidth(result.committedText()), result.deleteBeforeCursor(), result.sendEnter(), result.discardComposingText());
    }
    @Override public void setCandidateFilter(Predicate<String> filter) {
        if (filter == null || filter == candidateFilter) return;
        if (hasComposition() || !displayedCandidates().isEmpty()) { lastError = "請先完成組字後再更新字型服務。"; return; }
        try {
            GuanyinmaNative replacement = GuanyinmaNative.open(modelPath, configuration(chineseInputMethod()).toString(), filter);
            JSONObject state;
            try {
                state = parseSnapshot(replacement.snapshot());
                if (touchPhoneticGrid) {
                    state = parseSnapshot(replacement.apply(touchPhoneticGridOperation(true).toString()));
                }
                if (mode != InputEngine.InputMode.BOPOMOFO) state = parseSnapshot(replacement.apply(object("type", "set_english", "enabled", true).toString()));
            } catch (RuntimeException | LinkageError error) { replacement.close(); throw error; }
            nativeSession.close(); nativeSession = replacement; snapshot = state; candidateFilter = filter; lastError = null;
        } catch (RuntimeException error) { lastError = diagnostic(error); }
    }
    @Override public void setSpaceSelectsCandidates(boolean enabled) {
        if (enabled == spaceSelects) return;
        boolean old = spaceSelects; spaceSelects = enabled;
        operate(object("type", "set_smart_options", "options", smartOptions()));
        if (lastError != null) spaceSelects = old;
    }
    @Override public boolean spaceSelectsCandidates() { return spaceSelects; }
    void setTouchPhoneticGrid(boolean enabled) {
        if (touchPhoneticGrid == enabled) return;
        touchPhoneticGrid = enabled;
        operate(object("type", "set_smart_options", "options", smartOptions()));
        if (lastError != null) {
            touchPhoneticGrid = !enabled;
            return;
        }
        operate(touchPhoneticGridOperation(enabled));
        if (lastError != null) {
            String error = lastError;
            touchPhoneticGrid = !enabled;
            operate(object("type", "set_smart_options", "options", smartOptions()));
            lastError = error;
        }
    }
    private static JSONObject touchPhoneticGridOperation(boolean enabled) {
        return object("type", "set_touch_phonetic_grid", "enabled", enabled);
    }
    boolean touchPhoneticGridEnabled() { return touchPhoneticGrid; }
    boolean usesTouchPhoneticGrid() {
        return touchPhoneticGrid && isTouchSmartComposition();
    }
    @Override public void setUseBigrams(boolean enabled) {
        if (enabled == useBigrams) return;
        boolean old = useBigrams; useBigrams = enabled;
        try {
            apply(object("type", "set_learning_options", "options", learningOptions()));
            apply(object("type", "set_smart_options", "options", smartOptions()));
        } catch (RuntimeException error) { useBigrams = old; lastError = diagnostic(error); }
    }
    @Override public ChineseInputMethod chineseInputMethod() { return ChineseInputMethod.valueOf(text("method").toUpperCase(Locale.ROOT)); }
    @Override public TableInputOptions tableOptions() { return InputEngine.copyOptions(options); }
    @Override public void setTableOptions(TableInputOptions next) {
        if (hasComposition()) { lastError = "請先完成組字後再變更字表設定。"; return; }
        if (chineseInputMethod().isTable()) {
            operate(object("type", "set_table_options", "method", methodName(chineseInputMethod()), "options", tableOptionsJSON(next)));
            if (lastError != null) return;
        }
        options = InputEngine.copyOptions(next);
    }
    @Override public InputEngine.Result setChineseInputMethod(ChineseInputMethod method) {
        if (method == chineseInputMethod()) return InputEngine.Result.update();
        InputEngine.Result result = operateAfterPhoneticHandoff(
                object("type", "set_method", "method", methodName(method)));
        if (lastError == null) { clearOverlay(); options = new TableInputOptions(method); }
        return result;
    }
    @Override public InputEngine.Result setCompositionMode(BopomofoCompositionMode value) {
        return setChineseInputMethod(value == BopomofoCompositionMode.SMART ? ChineseInputMethod.SMART : ChineseInputMethod.TRADITIONAL);
    }
    @Override public BopomofoKeyboardLayout keyboardLayout() { return layout; }
    @Override public InputEngine.Result setKeyboardLayout(BopomofoKeyboardLayout value) {
        if (layout == value) return InputEngine.Result.update();
        InputEngine.Result result = operateAfterPhoneticHandoff(
                object("type", "set_layout", "layout", value.coreValue));
        if (lastError == null) { layout = value; clearOverlay(); }
        return result;
    }
    @Override public void setAssociatedPhraseDictionary(AssociatedPhraseDictionary value) {
        associated = value == null ? AssociatedPhraseDictionary.empty() : value;
        if (overlay == Overlay.ASSOCIATED) clearOverlay();
    }
    @Override public void setAllowedInputModes(Set<InputEngine.InputMode> allowed, InputEngine.InputMode preferred) { setAllowedInputModes(allowed, preferred, false); }
    @Override public void setAllowedInputModes(Set<InputEngine.InputMode> allowed, InputEngine.InputMode preferred, boolean selectPreferred) {
        allowedModes = allowed == null || allowed.isEmpty() ? EnumSet.allOf(InputEngine.InputMode.class) : EnumSet.copyOf(allowed);
        if (temporaryEnglish && !allowedModes.contains(InputEngine.InputMode.BOPOMOFO)) temporaryEnglish = false;
        if (selectPreferred || !allowedModes.contains(mode)) {
            reset(); if (lastError != null) return;
            setMode(allowedModes.contains(preferred) ? preferred : allowedModes.iterator().next()); shifted = temporaryEnglish = false;
        }
    }
    private InputEngine.Result setMode(InputEngine.InputMode value) {
        InputEngine.Result result = operateAfterPhoneticHandoff(
                object("type", "set_english", "enabled", value != InputEngine.InputMode.BOPOMOFO));
        if (lastError == null) { clearOverlay(); mode = value; }
        return result;
    }
    @Override public boolean restoreInputModeState(InputEngineModeState state) {
        if (hasComposition() || !displayedCandidates().isEmpty()) return false;
        setMode(allowedModes.contains(state.mode) ? state.mode : allowedModes.iterator().next());
        if (lastError != null) return false;
        temporaryEnglish = state.temporaryEnglish && mode == InputEngine.InputMode.ENGLISH && allowedModes.contains(InputEngine.InputMode.BOPOMOFO);
        shifted = state.shifted && !temporaryEnglish; hardwareFullWidth = state.hardwareFullWidth; return true;
    }
    private void endTemporaryEnglish() {
        setMode(allowedModes.contains(InputEngine.InputMode.BOPOMOFO) ? InputEngine.InputMode.BOPOMOFO : allowedModes.iterator().next());
        if (lastError == null) temporaryEnglish = shifted = false;
    }
    @Override public InputEngine.Result showTouchNumbers() {
        if (!allowedModes.contains(InputEngine.InputMode.NUMBER)) return InputEngine.Result.update();
        InputEngine.Result result = setMode(InputEngine.InputMode.NUMBER);
        if (lastError == null) shifted = temporaryEnglish = false;
        return result;
    }
    @Override public InputEngine.Result handleSoftKey(String value) {
        return handleSoftKey(value, false);
    }

    InputEngine.Result handleSoftKey(String value, boolean omitTone) {
        boolean restore = temporaryEnglish && !value.equals("SHIFT") && !value.equals("MODE");
        InputEngine.Result result;
        switch (value) {
            case "MODE" -> {
                if (temporaryEnglish) { temporaryEnglish = shifted = false; result = InputEngine.Result.update(); }
                else {
                    InputEngine.InputMode next = mode;
                    do { next = InputEngine.InputMode.values()[(next.ordinal() + 1) % InputEngine.InputMode.values().length]; } while (!allowedModes.contains(next));
                    result = setMode(next); if (lastError == null) shifted = false;
                }
            }
            case "SHIFT" -> {
                if (temporaryEnglish) { endTemporaryEnglish(); result = InputEngine.Result.update(); }
                else if (mode == InputEngine.InputMode.BOPOMOFO && allowedModes.contains(InputEngine.InputMode.ENGLISH)) {
                    result = setMode(InputEngine.InputMode.ENGLISH); if (lastError == null) { temporaryEnglish = true; shifted = false; }
                } else { shifted = !shifted; result = InputEngine.Result.update(); }
            }
            case "BACKSPACE" -> result = backspace();
            case "SPACE" -> result = space();
            case "ENTER" -> result = enter();
            case "ESCAPE" -> result = escape();
            case "SYMBOL" -> result = showOverlay(mode == InputEngine.InputMode.NUMBER
                    ? KeyboardLayoutProfile.NUMBER_SYMBOL_CANDIDATES : InputEngine.symbolCandidates());
            case "..." -> result = mode == InputEngine.InputMode.NUMBER
                    ? direct(value) : InputEngine.Result.update();
            case "EMOJI" -> result = showOverlay(InputEngine.emojiCandidates());
            default -> result = value.codePointCount(0, value.length()) == 1
                    ? character(value, true, omitTone) : InputEngine.Result.update();
        }
        if (restore && lastError == null) endTemporaryEnglish();
        return result;
    }
    private InputEngine.Result character(String value, boolean touch, boolean omitTone) {
        return character(value, touch, omitTone, false);
    }

    private InputEngine.Result character(String value, boolean touch, boolean omitTone,
            boolean mappedPhonetic) {
        if (mode != InputEngine.InputMode.BOPOMOFO) return direct(touch && shifted ? value.toUpperCase(Locale.ROOT) : value);
        if (touch && (value.equals("，") || value.equals("。")
                || value.equals("、") || value.equals("？") || isTouchLiteralPunctuation(value))) {
            return direct(value);
        }
        if (!touch && (chineseInputMethod() == ChineseInputMethod.SMART || chineseInputMethod().isTable())
                && value.length() == 1 && value.charAt(0) >= 'A' && value.charAt(0) <= 'Z') {
            if (chineseInputMethod() == ChineseInputMethod.SMART && !text("reading").isEmpty()) return InputEngine.Result.update();
            return direct(value);
        }
        clearOverlay();
        String key = value.toLowerCase(Locale.ROOT);
        boolean phoneticGridInput = (touch && omitTone)
                || (!touch && hardwareTouchSmartEditing && usesTouchPhoneticGrid());
        String operation = phoneticGridInput && isTouchSmartComposition()
                && key.length() == 1 && layout.isPhoneticKey(key.charAt(0))
                ? "touch_phonetic" : "character";
        JSONObject payload = object("type", operation, "text", key);
        if (mappedPhonetic && operation.equals("character")) {
            payload = object("type", operation, "text", key,
                    "modifiers", object("mapped_phonetic", true));
        }
        return offerAssociated(operate(payload));
    }

    private boolean isTouchLiteralPunctuation(String key) {
        if (chineseInputMethod().isTable()) return "@-;,./".contains(key);
        return KeyboardLayoutProfile.NUMBER_SYMBOL_CANDIDATES.contains(key)
                && !layout.isPhoneticKey(key.charAt(0));
    }

    @Override public InputEngine.Result handleHardwareCharacter(char value) {
        if (!prepareHardware()) return InputEngine.Result.update();
        if (overlay == Overlay.SYMBOLS && value >= '1' && value <= '9') return width(selectDisplayedCandidate(value - '1'));
        if (chineseInputMethod().isTable() && !displayedCandidates().isEmpty() && (value == '<' || value == '>')) { changePage(value == '<' ? -1 : 1); return InputEngine.Result.update(); }
        return width(character(String.valueOf(value), false, false));
    }
    InputEngine.Result handleHardwareCharacter(char value, boolean shift, boolean capsLock) {
        if (!prepareHardware()) return InputEngine.Result.update();
        if (overlay != Overlay.NONE || !hardwareSmartEditing) return handleHardwareCharacter(value);
        if (mode != InputEngine.InputMode.BOPOMOFO) return width(direct(String.valueOf(value)));
        clearOverlay();
        return width(offerAssociated(operate(object("type", "character", "text", String.valueOf(value),
                "modifiers", object("shift", shift, "caps_lock", capsLock)))));
    }
    InputEngine.Result handleMappedHardwarePhonetic(char value) {
        return prepareHardware() ? width(character(String.valueOf(value), false, false, true))
                : InputEngine.Result.update();
    }
    @Override public InputEngine.Result commitHardwareLiteral(char value) { return prepareHardware() ? width(direct(String.valueOf(value))) : InputEngine.Result.update(); }
    @Override public InputEngine.Result handleHardwareSpace() { return prepareHardware() ? space(hardwareFullWidth) : InputEngine.Result.update(); }
    @Override public InputEngine.Result toggleHardwareLanguage() {
        if (!prepareHardware()) return InputEngine.Result.update();
        InputEngine.Result result = setMode(mode == InputEngine.InputMode.BOPOMOFO ? InputEngine.InputMode.ENGLISH : InputEngine.InputMode.BOPOMOFO);
        if (lastError == null) shifted = false; return result;
    }
    @Override public InputEngine.Result toggleHardwareWidth() { if (prepareHardware()) hardwareFullWidth = !hardwareFullWidth; return InputEngine.Result.update(); }
    @Override public InputEngine.Result commitHardwarePunctuation(String value) {
        if (!prepareHardware() || (!text("reading").isEmpty() && chineseInputMethod() != ChineseInputMethod.SMART)) return InputEngine.Result.update();
        return direct(value);
    }
    @Override public InputEngine.Result showHardwareSymbols() {
        if (!prepareHardware() || (!text("reading").isEmpty() && chineseInputMethod() != ChineseInputMethod.SMART)) return InputEngine.Result.update();
        return showOverlay(InputEngine.symbolCandidates());
    }
    private boolean prepareHardware() { long before = failureEpoch; prepareForHardwareInput(); return before == failureEpoch; }
    @Override public void prepareForHardwareInput() { if (temporaryEnglish) endTemporaryEnglish(); setHardwareSmartEditing(!hardwareTouchSmartEditing); }
    @Override public void setHardwareTouchSmartEditing(boolean enabled) {
        if (enabled == hardwareTouchSmartEditing) return;
        if (hasComposition()) { lastError = "請先完成組字後再變更實體鍵盤設定。"; return; }
        boolean old = hardwareTouchSmartEditing;
        hardwareTouchSmartEditing = enabled;
        try { apply(object("type", "set_smart_options", "options", smartOptions())); }
        catch (RuntimeException error) { hardwareTouchSmartEditing = old; failureEpoch++; lastError = diagnostic(error); }
    }
    @Override public void setHardwareSmartEditing(boolean enabled) {
        if (enabled == hardwareSmartEditing) return;
        boolean old = hardwareSmartEditing; hardwareSmartEditing = enabled;
        try {
            apply(object("type", "set_profile", "profile", enabled ? "desktop" : "touch"));
            apply(object("type", "set_smart_options", "options", smartOptions()));
            apply(object("type", "set_behaviors", "behaviors", behaviorOptions()));
        } catch (RuntimeException error) { hardwareSmartEditing = old; failureEpoch++; lastError = diagnostic(error); }
    }
    private InputEngine.Result showOverlay(List<String> values) {
        InputEngine.Result result = finishCompositionForInputHandoff();
        if (lastError == null) { overlay = Overlay.SYMBOLS; overlayCandidates = visible(values); overlayPage = overlayHighlight = 0; }
        return result;
    }
    @Override public InputEngine.Result space() { return space(false); }
    private InputEngine.Result space(boolean fullWidth) {
        if (overlay != Overlay.NONE) { changePage(1); return InputEngine.Result.update(); }
        if (!hasComposition()) return InputEngine.Result.commit(fullWidth ? "　" : " ");
        if (fullWidth && chineseInputMethod() == ChineseInputMethod.SMART && text("reading").isEmpty() && !spaceSelects && array("candidates").length() == 0) return operate(object("type", "direct_text", "text", "　"));
        return offerAssociated(key("space"));
    }
    @Override public InputEngine.Result openSmartCandidates() {
        if (chineseInputMethod() != ChineseInputMethod.SMART || mode != InputEngine.InputMode.BOPOMOFO) return InputEngine.Result.update();
        if (!text("reading").isEmpty()) return key("space");
        if (array("candidates").length() > 0) { changePage(1); return InputEngine.Result.update(); }
        if (array("readings").length() == 0) return InputEngine.Result.update();
        int index = hardwareSmartEditing
                ? Math.max(0, Math.min(number("reading_cursor") - (hardwareOptions.cursorAtEnd() ? 1 : 0), array("readings").length() - 1))
                : array("readings").length() - 1;
        return operate(object("type", "open_candidates", "index", index));
    }
    /** Close touch candidates without selecting or cancelling composition. */
    @Override public InputEngine.Result closeTouchSmartCandidates() {
        if (!isTouchSmartComposition() || showsPhoneticSuggestions() || displayedCandidates().isEmpty()) {
            return InputEngine.Result.update();
        }
        boolean returnToEnd = overlay == Overlay.NONE && array("candidates").length() > 0
                && text("reading").isEmpty();
        clearOverlay();
        InputEngine.Result result = operate(object("type", "close_candidates"));
        if (returnToEnd && lastError == null && result.committedText().isEmpty()
                && !result.deleteBeforeCursor() && !result.sendEnter() && !result.discardComposingText()) {
            return operate(object("type", "set_cursor", "index", array("readings").length()));
        }
        return result;
    }
    @Override public InputEngine.Result enter() {
        if (overlay == Overlay.ASSOCIATED) { clearOverlay(); return InputEngine.Result.enter(); }
        if (overlay != Overlay.NONE) return selectHighlightedCandidate();
        if (isTouchSmartComposition() && hasComposition()) {
            // A local composition consumes this Enter, including a candidate selection.
            InputEngine.Result result = key("return");
            if (lastError == null && hasComposition() && !hasPendingPhoneticReading()
                    && text("reading").isEmpty()) {
                result = mergeEffects(result, finishCompositionForInputHandoff());
            }
            return new InputEngine.Result(result.committedText(), result.deleteBeforeCursor(),
                    false, result.discardComposingText());
        }
        if (hasPendingPhoneticReading()) {
            InputEngine.Result result = offerAssociated(key("return"));
            return new InputEngine.Result(result.committedText(), result.deleteBeforeCursor(),
                    lastError == null && !hasPendingPhoneticReading(), result.discardComposingText());
        }
        if (!hasComposition() && displayedCandidates().isEmpty()) return InputEngine.Result.enter();
        return offerAssociated(key("return"));
    }
    @Override public InputEngine.Result backspace() { clearOverlay(); return !hasComposition() ? InputEngine.Result.delete() : key("backspace"); }
    @Override public InputEngine.Result deleteForward() {
        clearOverlay();
        if (!hasComposition()) return InputEngine.Result.update();
        InputEngine.Result result = key("delete");
        // Android finishComposingText preserves marked text. When Delete removes
        // the final reading, replace that range with empty text instead.
        return new InputEngine.Result(result.committedText(), result.deleteBeforeCursor(), result.sendEnter(),
                result.discardComposingText() || (lastError == null && !hasComposition()
                        && result.committedText().isEmpty()));
    }
    @Override public InputEngine.Result escape() {
        if (overlay != Overlay.NONE) { clearOverlay(); return InputEngine.Result.update(); }
        if (!hardwareSmartEditing) { boolean had = hasComposition(); reset(); return had && lastError == null ? InputEngine.Result.discardComposition() : InputEngine.Result.update(); }
        boolean hadComposition = hasComposition();
        InputEngine.Result result = key("escape");
        // Finishing an Android marked range preserves its text. Replace the
        // range only when Escape actually cancelled the core composition.
        return new InputEngine.Result(result.committedText(), result.deleteBeforeCursor(), result.sendEnter(),
                result.discardComposingText() || (hadComposition && lastError == null
                        && !hasComposition() && result.committedText().isEmpty()));
    }
    @Override public InputEngine.Result selectDisplayedCandidate(int index) {
        List<String> values = displayedCandidates();
        if (index < 0 || index >= values.size()) return InputEngine.Result.update();
        return overlay != Overlay.NONE ? direct(values.get(index)) : offerAssociated(operate(object("type", "select", "index", index)));
    }
    @Override public InputEngine.Result selectHighlightedCandidate() { return selectDisplayedCandidate(highlightedIndex()); }
    @Override public void moveHighlight(int delta) {
        if (overlay != Overlay.NONE) {
            if (!overlayCandidates.isEmpty()) { int target = Math.floorMod(overlayPage * PAGE_SIZE + overlayHighlight + delta, overlayCandidates.size()); overlayPage = target / PAGE_SIZE; overlayHighlight = target % PAGE_SIZE; }
        } else if (array("candidates").length() > 0) {
            int current = page() * PAGE_SIZE + highlightedIndex();
            int target = Math.floorMod(current + delta, array("candidates").length());
            operate(object("type", "move_highlight", "delta", target - current));
        }
    }
    @Override public void changePage(int delta) {
        if (overlay == Overlay.NONE) operate(object("type", "page", "delta", delta));
        else if (pageCount() > 0) { overlayPage = Math.floorMod(overlayPage + delta, pageCount()); overlayHighlight = 0; }
    }
    @Override public boolean moveSmartCompositionCursor(int delta) {
        if (smartCompositionCursor() < 0 || !text("reading").isEmpty()) return false;
        operate(object("type", "close_candidates"));
        if (lastError != null) return false;
        operate(object("type", "set_cursor", "index", Math.max(0, Math.min(number("reading_cursor") + delta, array("readings").length()))));
        return lastError == null;
    }
    @Override public int smartCompositionCursor() { return hardwareSmartEditing && chineseInputMethod() == ChineseInputMethod.SMART && array("readings").length() > 0 ? number("reading_cursor") : -1; }
    @Override public List<String> touchSmartCells() { return touchSmartCells(11); }
    @Override public List<String> touchSmartCells(int cellCount) {
        if (!isTouchSmartComposition() || cellCount < 1) return List.of();
        ArrayList<String> result = new ArrayList<>();
        try {
            JSONArray segments = array("segments");
            for (int i = 0; i < segments.length(); ++i) {
                JSONObject segment = segments.getJSONObject(i);
                int span = segment.getInt("span");
                String text = segment.getString("text");
                int count = text.codePointCount(0, text.length());
                for (int j = 0; j < span; ++j) {
                    int start = text.offsetByCodePoints(0, j * count / span);
                    int end = text.offsetByCodePoints(0, (j + 1) * count / span);
                    result.add(text.substring(start, end));
                }
            }
        } catch (JSONException error) { throw new IllegalStateException("Invalid Guanyinma segments", error); }
        if (usesTouchPhoneticGrid() && hasPendingPhoneticReading()) {
            List<String> provisional = provisionalPhoneticCells();
            int remaining = Math.max(0, cellCount - result.size());
            result.addAll(provisional.subList(0, Math.min(remaining, provisional.size())));
            return List.copyOf(result);
        }
        return List.copyOf(result);
    }
    List<String> localSmartReadings() {
        if (!isTouchSmartComposition()) return List.of();
        if (snapshot.has("local_readings")) return List.copyOf(strings(array("local_readings")));
        ArrayList<String> labels = new ArrayList<>();
        for (String query : strings(array("readings"))) {
            if (query.length() != 2) { labels.add(""); continue; }
            String label = readingLabels.get(query);
            if (label == null) {
                try {
                    JSONObject request = object("operation", "decode", "qstring", query,
                            "options", object("separator", "space", "query", "canonical"));
                    label = new JSONObject(nativeSession.readingForQuery(request.toString())).getString("reading");
                    if (readingLabels.size() >= 256) readingLabels.clear();
                    readingLabels.put(query, label);
                } catch (JSONException error) { throw new IllegalStateException("Invalid reading display", error); }
            }
            labels.add(label);
        }
        // Pending continuous input is displayed verbatim: only Rust determines syllable boundaries.
        if (!text("reading").isEmpty()) labels.add(text("reading"));
        return List.copyOf(labels);
    }

    /** Keyboard-only unmatched reading; Rust supplies the syllable boundaries. */
    String pendingSmartReading() {
        if (!isTouchSmartComposition()) return "";
        if (!usesTouchPhoneticGrid()) return readingText();
        List<String> readings = localSmartReadings();
        int matched = Math.min(touchSmartCells().size(), readings.size());
        return String.join("", readings.subList(matched, readings.size()));
    }

    private List<String> provisionalPhoneticCells() {
        JSONArray cells = snapshot.optJSONArray("phonetic_grid");
        return cells == null ? List.of() : strings(cells);
    }
    @Override public int touchSmartEditableCount() {
        JSONArray provisional = snapshot.optJSONArray("phonetic_grid");
        return array("readings").length() + (provisional == null ? 0 : provisional.length());
    }
    @Override public boolean selectTouchSmartCell(int index) {
        if (!isTouchSmartComposition() || index < 0 || index >= touchSmartEditableCount()) return false;
        try {
            int openedIndex = snapshot.optInt("phonetic_grid_candidate_target", -1);
            if (!usesTouchPhoneticGrid()) {
                JSONArray spans = array("candidate_spans");
                openedIndex = spans.length() == 0 ? -1 : spans.getJSONObject(0).getInt("start");
            }
            if (openedIndex == index) {
                operate(object("type", "close_candidates"));
            } else {
                operate(object("type", "open_candidates", "index", index));
            }
            return lastError == null;
        } catch (JSONException error) { lastError = diagnostic(error); return false; }
    }
    @Override public int composingCaretUtf16Offset() { String value = composingText(); return value.offsetByCodePoints(0, Math.min(number("cursor"), value.codePointCount(0, value.length()))); }
    @Override public void reset() {
        operate(object("type", "reset")); if (lastError != null) return;
        clearOverlay(); if (temporaryEnglish) endTemporaryEnglish(); shifted = false;
    }
    @Override public String readingText() { return text("reading"); }
    @Override public String composingText() { return text("visible_text"); }
    @Override public String completedSmartText() { return chineseInputMethod() == ChineseInputMethod.SMART ? text("composition") : ""; }
    @Override public boolean hasComposition() { return !composingText().isEmpty(); }
    @Override public boolean isTouchSmartComposition() { return chineseInputMethod() == ChineseInputMethod.SMART && mode == InputEngine.InputMode.BOPOMOFO && !hardwareSmartEditing; }
    @Override public BopomofoCompositionMode compositionMode() { return chineseInputMethod() == ChineseInputMethod.SMART ? BopomofoCompositionMode.SMART : BopomofoCompositionMode.TRADITIONAL; }
    @Override public List<String> displayedCandidates() {
        if (overlay == Overlay.NONE) return strings(array("displayed_candidates"));
        int start = overlayPage * PAGE_SIZE; return start >= overlayCandidates.size() ? List.of() : overlayCandidates.subList(start, Math.min(start + PAGE_SIZE, overlayCandidates.size()));
    }
    @Override public int page() { return overlay == Overlay.NONE ? number("page") : overlayPage; }
    @Override public int pageCount() { return overlay == Overlay.NONE ? number("page_count") : (overlayCandidates.size() + PAGE_SIZE - 1) / PAGE_SIZE; }
    @Override public int highlightedIndex() { return displayedCandidates().isEmpty() ? -1 : overlay == Overlay.NONE ? snapshot.optInt("highlight", 0) : overlayHighlight; }
    @Override public boolean isEnglishMode() { return mode == InputEngine.InputMode.ENGLISH; }
    @Override public InputEngine.InputMode inputMode() { return mode; }
    @Override public boolean isShifted() { return shifted; }
    @Override public boolean isTemporaryEnglish() { return temporaryEnglish; }
    @Override public boolean isHardwareFullWidth() { return hardwareFullWidth; }
    @Override public boolean isShowingAssociatedPhrases() { return overlay == Overlay.ASSOCIATED; }
    boolean hasPendingPhoneticReading() { return snapshot.optBoolean("phonetic_pending"); }
    boolean showsPhoneticSuggestions() {
        return overlay == Overlay.NONE && snapshot.optBoolean("phonetic_suggestions");
    }
    boolean phoneticSpaceFirstTone() { return snapshot.optBoolean("phonetic_space_first_tone"); }
    @Override public boolean isShowingSmartCandidates() {
        return chineseInputMethod() == ChineseInputMethod.SMART && overlay == Overlay.NONE
                && !showsPhoneticSuggestions() && array("candidates").length() > 0;
    }
    @Override public InputEngine.Result finishCompositionForModeSwitch() { return finishCompositionForInputHandoff(); }
    @Override public InputEngine.Result finishCompositionForKeyboardHide() {
        boolean hadComposition = hasComposition();
        if (!hadComposition) { clearOverlay(); return InputEngine.Result.update(); }
        if (usesTouchPhoneticGrid() && hasPendingPhoneticReading()) {
            return keyboardHideResult(true, finishCompositionForInputHandoff());
        }
        InputEngine.Result result = InputEngine.Result.update();
        if (chineseInputMethod() == ChineseInputMethod.SMART && !text("reading").isEmpty()) {
            result = mergeEffects(result, operate(object("type", "close_candidates")));
            if (lastError != null) return keyboardHideResult(hadComposition, result);
            if (!text("reading").isEmpty()) {
                // The public touch Escape clears the entire composition. The
                // core key only cancels this pending reading after closing its list.
                result = mergeEffects(result, key("escape"));
                if (lastError != null) return keyboardHideResult(hadComposition, result);
            }
        } else if (chineseInputMethod() == ChineseInputMethod.TRADITIONAL
                && !text("reading").isEmpty() && array("candidates").length() == 0) {
            result = mergeEffects(result, key("escape"));
            if (lastError != null) return keyboardHideResult(hadComposition, result);
        }
        result = mergeEffects(result, operate(object("type", "finish_composition",
                "complete_reading", false, "select_highlighted_candidate", true, "discard_table_code", true)));
        if (lastError != null) return keyboardHideResult(hadComposition, result);
        clearOverlay();
        return keyboardHideResult(hadComposition, result);
    }

    private InputEngine.Result keyboardHideResult(boolean hadComposition, InputEngine.Result result) {
        // Android finishComposingText keeps raw marked text. Replace a cancelled
        // reading/code with empty text instead, including a successful cancel
        // before a later operation failed. Preserve the error and any real commit.
        return new InputEngine.Result(result.committedText(), result.deleteBeforeCursor(), result.sendEnter(),
                result.discardComposingText() || (hadComposition && !hasComposition() && result.committedText().isEmpty()));
    }

    private InputEngine.Result operateAfterPhoneticHandoff(JSONObject operation) {
        if (!hasPendingPhoneticReading()
                && !(isTouchSmartComposition() && !text("reading").isEmpty())) return operate(operation);
        InputEngine.Result finished = finishCompositionForInputHandoff();
        return lastError == null ? mergeEffects(finished, operate(operation)) : finished;
    }

    private static InputEngine.Result mergeEffects(InputEngine.Result first, InputEngine.Result next) {
        return new InputEngine.Result(first.committedText() + next.committedText(),
                first.deleteBeforeCursor() || next.deleteBeforeCursor(), first.sendEnter() || next.sendEnter(),
                first.discardComposingText() || next.discardComposingText());
    }

    @Override public InputEngine.Result finishCompositionForInputHandoff() {
        if (isTouchSmartComposition() && !hasPendingPhoneticReading() && !text("reading").isEmpty()) {
            return finishCompositionForKeyboardHide();
        }
        if (hasPendingPhoneticReading()) {
            // Finish the usable Smart text and discard unresolved raw phonetics.
            InputEngine.Result result = operate(object("type", "finish_composition",
                    "complete_reading", false, "select_highlighted_candidate", false,
                    "discard_table_code", false));
            if (lastError == null) clearOverlay();
            return result;
        }
        if (!hasComposition()) { clearOverlay(); return InputEngine.Result.update(); }
        if (chineseInputMethod() != ChineseInputMethod.SMART && array("candidates").length() > 0) {
            InputEngine.Result result = operate(object("type", "select", "index", highlightedIndex()));
            if (lastError != null) return result;
            operate(object("type", "reset")); if (lastError == null) clearOverlay(); return result;
        }
        InputEngine.Result result = operate(object("type", "finish")); if (lastError == null) clearOverlay(); return result;
    }
    @Override public InputEngine.Result refreshUserData() { return operate(object("type", "save_learning")); }
    void resetLearning() { apply(object("type", "reset_method_learning", "method", "smart")); }
    static void resetLearning(String modelPath, String userDatabasePath) {
        try (GuanyinmaInputEngine engine = new GuanyinmaInputEngine(modelPath, userDatabasePath, text -> true)) { engine.resetLearning(); }
    }
    @Override public void close() { if (nativeSession != null) { nativeSession.close(); nativeSession = null; } }
}
