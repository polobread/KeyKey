package tw.chichi77.keykey.android;

import static org.junit.Assert.*;
import org.junit.Assume;
import org.junit.Before;
import org.junit.Test;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Predicate;

/** A small real-JNI adapter suite. Full algorithm coverage belongs to core CI. */
public final class GuanyinmaIntegrationTest {
    @Before public void requireExplicitHostJNIHarness() {
        Assume.assumeTrue("Run through the Guanyinma host JNI integration harness",
                Boolean.getBoolean("keykey.guanyinma.integration"));
    }
    private static final class Fixture implements AutoCloseable {
        final Path directory = Files.createTempDirectory("KeyKey-Android-JNI-");
        final String model = System.getProperty("keykey.smart.database");
        final Path user = directory.resolve("Rust 使用者 資料.db");
        Fixture() throws Exception { assertNotNull(model); assertTrue(Files.isRegularFile(Path.of(model))); }
        GuanyinmaInputEngine engine(ChineseInputMethod method, Predicate<String> filter) {
            return new GuanyinmaInputEngine(model, user.toString(), method, BopomofoKeyboardLayout.STANDARD,
                    new TableInputOptions(method), false, true, false, filter);
        }
        HostInputEngine facade() {
            return new HostInputEngine(model, user.toString(), ChineseInputMethod.TRADITIONAL,
                    BopomofoKeyboardLayout.STANDARD, new TableInputOptions(ChineseInputMethod.TRADITIONAL),
                    false, true, text -> true);
        }
        @Override public void close() throws Exception {
            try (var paths = Files.walk(directory)) {
                for (Path path : paths.sorted(Comparator.reverseOrder()).toList()) Files.deleteIfExists(path);
            }
        }
    }
    private static void type(InputEngine engine, String text, boolean hardware) {
        for (char value : text.toCharArray()) {
            if (hardware) engine.handleHardwareCharacter(value); else engine.handleSoftKey(String.valueOf(value));
        }
    }
    @Test public void aMappedPhysicalInitialContinuesTraditionalReadingInsteadOfSelectingByItsStandardDigit()
            throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            type(engine, "su3", true);
            String selected = engine.displayedCandidates().get(0);
            InputEngine.Result result = engine.handleMappedHardwarePhonetic('2');
            assertEquals(selected, result.committedText());
            engine.acknowledgeHostEffects();
            assertEquals("ㄉ", engine.composingText());
        }
    }

    @Test public void shiftedPhysicalInitialUsesTheSameSmartReadingPipeline() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            engine.setChineseInputMethod(ChineseInputMethod.SMART);
            engine.setHardwareSmartEditing(true);
            engine.handleMappedHardwarePhonetic(XperiaProPhoneticKeyboard.standardKey(
                    android.view.KeyEvent.KEYCODE_Z, true));
            engine.handleMappedHardwarePhonetic(XperiaProPhoneticKeyboard.standardKey(
                    android.view.KeyEvent.KEYCODE_I, false));
            engine.handleMappedHardwarePhonetic(XperiaProPhoneticKeyboard.standardKey(
                    android.view.KeyEvent.KEYCODE_E, false));
            assertEquals("法", engine.completedSmartText());
        }
    }

    @Test public void touchNumberEntryPreservesCompositionThroughHostFacade() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            engine.setChineseInputMethod(ChineseInputMethod.SMART);
            type(engine, "su3", false);
            String expected = engine.completedSmartText();
            assertFalse(expected.isEmpty());
            var result = engine.showTouchNumbers();
            assertEquals(InputEngine.InputMode.NUMBER, engine.inputMode());
            assertEquals(expected, result.committedText());
            assertFalse(result.deleteBeforeCursor());
            assertFalse(result.sendEnter());
            assertFalse(engine.hasComposition());
            engine.acknowledgeHostEffects();
            assertEquals("0", engine.handleSoftKey("0").committedText());
        }
    }

    @Test public void touchAtSignAndPunctuationUseAsciiWithoutTakingReadingKeys() throws Exception {
        try (Fixture fixture = new Fixture()) {
            for (var method : ChineseInputMethod.values()) {
                try (var engine = fixture.engine(method, text -> true)) {
                    assertEquals("@", engine.handleSoftKey("@").committedText());
                    if (method.isTable()) {
                        for (String key : List.of("-", ";", ",", ".", "/")) {
                            assertEquals(key, engine.handleSoftKey(key).committedText());
                        }
                    } else {
                        engine.handleSoftKey("/");
                        assertEquals("ㄥ", engine.readingText());
                        engine.reset();
                        engine.setKeyboardLayout(BopomofoKeyboardLayout.HSU);
                        for (String key : List.of("-", ";", ",", ".", "/")) {
                            assertEquals(key, engine.handleSoftKey(key).committedText());
                        }
                    }
                    assertNull(engine.lastError());
                }
            }
            try (var engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                type(engine, "su3", false);
                assertEquals("你@", engine.handleSoftKey("@").committedText());
                assertFalse(engine.hasComposition());
                assertEquals("，", engine.handleSoftKey("，").committedText());
                assertEquals("。", engine.handleSoftKey("。").committedText());
            }
        }
    }

    @Test public void numberSymbolCandidatesAreAsciiAndChineseAndEnglishKeepTheirPalette() throws Exception {
        try (Fixture fixture = new Fixture();
                var engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            for (int i = 0; i < 2; i++) {
                engine.handleSoftKey("SYMBOL");
                assertEquals(10, engine.pageCount());
                engine.changePage(2);
                assertEquals("＠", engine.selectDisplayedCandidate(8).committedText());
                engine.handleSoftKey("MODE");
            }
            assertEquals("...", engine.handleSoftKey("...").committedText());
            engine.handleSoftKey("SYMBOL");
            assertEquals(4, engine.pageCount());
            var choices = new java.util.HashSet<String>();
            for (int page = 0; page < 4; page++) {
                choices.addAll(engine.displayedCandidates());
                if (page < 3) engine.changePage(1);
            }
            assertEquals(32, choices.size());
            assertTrue(choices.containsAll(List.of("@", "#", "/", "?", "+", "-")));
            assertTrue(choices.stream().allMatch(key -> key.length() == 1 && key.charAt(0) < 0x7f));
        }
    }

    @Test public void tableKeypadSelectionMapsToDisplayedCandidate() throws Exception {
        for (var method : new ChineseInputMethod[]{ChineseInputMethod.CANGJIE, ChineseInputMethod.SIMPLEX}) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(method, text -> true)) {
                type(engine, "a", true);
                engine.handleHardwareSpace();
                assertFalse(engine.displayedCandidates().isEmpty());
                String selected = engine.displayedCandidates().get(0);
                int index = HardwareShortcut.keypadCandidateIndex(true, method, "asdfghjk", true,
                        android.view.KeyEvent.KEYCODE_NUMPAD_1);
                assertEquals(selected, engine.selectDisplayedCandidate(index).committedText());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void physicalSelectionBindingsReachRustForOrdinaryAndTwoRowModes() throws Exception {
        for (String keys : HardwareSmartSettings.SELECTION_KEY_CHOICES) for (boolean twoRows : new boolean[]{false, true}) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareSelectionKeys(keys);
                engine.setHardwareTouchSmartEditing(twoRows);
                engine.setHardwareSmartEditing(!twoRows);
                type(engine, "su3", true);
                engine.openSmartCandidates();
                assertFalse(engine.displayedCandidates().isEmpty());
                String selected = engine.displayedCandidates().get(0);
                engine.handleHardwareCharacter(keys.charAt(0));
                assertTrue(engine.displayedCandidates().isEmpty());
                assertEquals(selected, engine.composingText());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void hardwareProfilesUseDesktopOptionsAndKeepTouchBoundaries() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            var options = new HardwareSmartSettings.Options(true, true, true, true, 16, true, true);
            engine.setHardwareOptions(options);
            engine.setHardwareSmartEditing(true);
            engine.setKeyboardLayout(BopomofoKeyboardLayout.HANYU_PINYIN);
            type(engine, "nihao", true);
            assertNull(engine.lastError());
            assertTrue(engine.composingText(), engine.composingText().contains("你好"));
            assertEquals("你好", engine.enter().committedText());
            engine.handleHardwareCharacter('N', false, true);
            assertTrue(engine.hasPendingPhoneticReading());
            engine.escape();
            assertFalse(engine.hasComposition());
            engine.setHardwareSmartEditing(false); // same stored choices must not change touch behavior
            engine.setKeyboardLayout(BopomofoKeyboardLayout.STANDARD);
            type(engine, "su3cl3", false);
            assertEquals("你好", engine.completedSmartText());
            assertEquals("你好", engine.enter().committedText());
            assertNull(engine.lastError());
        }
    }

    @Test public void hardwareTwoRowOmissionUsesFiveLayoutsWithOrWithoutExplicitTones() throws Exception {
        record Sample(BopomofoKeyboardLayout layout, String plain, String toned) {}
        for (var sample : List.of(new Sample(BopomofoKeyboardLayout.STANDARD, "sucl", "su3cl3"),
                new Sample(BopomofoKeyboardLayout.HSU, "nehw", "nefhwf"),
                new Sample(BopomofoKeyboardLayout.ETEN, "nehz", "ne3hz3"),
                new Sample(BopomofoKeyboardLayout.ETEN26, "nehz", "nejhzj"),
                new Sample(BopomofoKeyboardLayout.HANYU_PINYIN, "nihao", "ni3hao3"))) {
            for (boolean omit : new boolean[]{false, true}) {
                try (Fixture fixture = new Fixture();
                        GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                    engine.setKeyboardLayout(sample.layout());
                    engine.setHardwareOptions(new HardwareSmartSettings.Options(omit, true, false, true, 20, true, true));
                    engine.setHardwareTouchSmartEditing(true);
                    engine.setTouchPhoneticGrid(omit);
                    for (String keys : omit ? new String[]{sample.plain(), sample.toned()}
                            : new String[]{sample.toned()}) {
                        type(engine, keys, true);
                        assertTrue(engine.isTouchSmartComposition());
                        assertEquals(List.of("你", "好"), engine.touchSmartCells(9));
                        assertEquals(2, engine.touchSmartEditableCount());
                        assertEquals("你好", engine.enter().committedText());
                        assertFalse(engine.hasComposition());
                        assertEquals("", engine.finishCompositionForInputHandoff().committedText());
                        assertNull(engine.lastError());
                    }
                }
            }
        }
    }

    @Test public void omissionSpaceSpecifiesFinalFirstToneThenInsertsBlanksInVirtualAndPhysicalTwoRowModes() throws Exception {
        for (boolean twoRows : new boolean[]{false, true}) {
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareTouchSmartEditing(twoRows);
                engine.setTouchPhoneticGrid(true);
                for (char ch : "ejo2u/u.cp2jia8".toCharArray()) {
                    if (twoRows) engine.handleHardwareCharacter(ch);
                    else engine.handleSoftKey(String.valueOf(ch), true);
                }
                var raw = List.of("ㄍㄨㄟ", "ㄉㄧㄥ", "ㄧㄡ", "ㄏㄣ", "ㄉㄨㄛ", "ㄇㄚ");
                assertEquals(raw, engine.localSmartReadings());
                assertTrue(engine.phoneticSpaceFirstTone());
                assertUpdate(twoRows ? engine.handleHardwareSpace() : engine.space());
                assertFalse(engine.phoneticSpaceFirstTone());
                assertEquals(raw, engine.localSmartReadings());
                assertTrue(engine.selectTouchSmartCell(5));
                int mother = engine.displayedCandidates().indexOf("媽"); assertTrue(mother >= 0);
                assertUpdate(engine.selectDisplayedCandidate(mother));
                assertUpdate(twoRows ? engine.handleHardwareSpace() : engine.space());
                assertEquals(List.of("ㄍㄨㄟ", "ㄉㄧㄥ", "ㄧㄡ", "ㄏㄣ", "ㄉㄨㄛ", "ㄇㄚ", ""), engine.localSmartReadings());
                assertTrue(engine.selectTouchSmartCell(1));
                int ding = engine.displayedCandidates().indexOf("丁"); assertTrue(ding >= 0);
                assertUpdate(engine.selectDisplayedCandidate(ding));
                assertFalse(engine.backspace().deleteBeforeCursor());
                assertUpdate(twoRows ? engine.handleHardwareSpace() : engine.space());
                assertEquals("規丁有很多媽 ", engine.enter().committedText());
                assertTrue(engine.localSmartReadings().isEmpty());
                assertTrue(engine.enter().sendEnter());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void ordinaryPhysicalSpaceCompletesOnlyTheLastFirstToneThenInsertsABlank() throws Exception {
        try (Fixture fixture = new Fixture();
                GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            engine.setHardwareOptions(new HardwareSmartSettings.Options(true, true, false, true, 10, false, false));
            type(engine, "ejo2u/u.cp2jia8", true);
            assertFalse(engine.isTouchSmartComposition());
            assertUpdate(engine.handleHardwareSpace());
            assertFalse(engine.completedSmartText().endsWith(" "));
            assertTrue(engine.displayedCandidates().isEmpty());
            assertUpdate(engine.handleHardwareSpace());
            String first = engine.enter().committedText();
            assertEquals(7, first.codePointCount(0, first.length()));
            assertTrue(first.endsWith(" "));
            record Sample(BopomofoKeyboardLayout layout, String toned) {}
            for (var sample : List.of(new Sample(BopomofoKeyboardLayout.STANDARD, "su3cl3"),
                    new Sample(BopomofoKeyboardLayout.HSU, "nefhwf"),
                    new Sample(BopomofoKeyboardLayout.ETEN, "ne3hz3"),
                    new Sample(BopomofoKeyboardLayout.ETEN26, "nejhzj"),
                    new Sample(BopomofoKeyboardLayout.HANYU_PINYIN, "ni3hao3"))) {
                engine.setKeyboardLayout(sample.layout());
                for (boolean omit : new boolean[]{false, true}) {
                    engine.setHardwareOptions(new HardwareSmartSettings.Options(omit, true, false, true, 10, false, false));
                    type(engine, sample.toned(), true);
                    assertUpdate(engine.handleHardwareSpace());
                    assertEquals("你好 ", engine.enter().committedText());
                }
            }
            assertNull(engine.lastError());
        }
    }

    @Test public void hardwareTwoRowGridKeepsNineCellsAcrossVirtualTransitions() throws Exception {
        try (Fixture fixture = new Fixture();
                GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            engine.setHardwareOptions(new HardwareSmartSettings.Options(true, false, false, false, 20, false, false));
            engine.setTouchPhoneticGrid(true);
            // The grid stays enabled: only the physical/virtual frontend flag changes.
            for (boolean twoRows : new boolean[]{true, false, true}) {
                engine.setHardwareTouchSmartEditing(twoRows);
                int limit = twoRows ? 9 : 11;
                StringBuilder prefix = new StringBuilder();
                for (int syllable = 0; syllable < limit; syllable++) {
                    for (char key : "su".toCharArray()) {
                        InputEngine.Result result = twoRows ? engine.handleHardwareCharacter(key)
                                : engine.handleSoftKey(String.valueOf(key), true);
                        prefix.append(result.committedText());
                    }
                }
                assertEquals("", prefix.toString());
                assertEquals(limit, engine.touchSmartEditableCount());
                for (char key : "su".toCharArray()) {
                    InputEngine.Result result = twoRows ? engine.handleHardwareCharacter(key)
                            : engine.handleSoftKey(String.valueOf(key), true);
                    prefix.append(result.committedText());
                }
                assertFalse("The first complete word must roll out at the next syllable", prefix.isEmpty());
                assertTrue(engine.touchSmartEditableCount() <= limit);
                prefix.append(engine.enter().committedText());
                assertEquals(limit + 1, prefix.codePointCount(0, prefix.length()));
                assertFalse(engine.hasComposition());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void hardwareEscapeClearsCompletedTextOnlyWhenEnabled() throws Exception {
        for (boolean clear : new boolean[] {false, true}) {
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareOptions(new HardwareSmartSettings.Options(false, false, false, clear, 10, false, false));
                engine.setHardwareSmartEditing(true);
                type(engine, "su3", true);
                assertEquals("你", engine.completedSmartText());
                InputEngine.Result result = engine.escape();
                assertEquals("", result.committedText());
                assertFalse(result.deleteBeforeCursor());
                assertFalse(result.sendEnter());
                assertEquals(clear, result.discardComposingText());
                assertEquals(!clear, engine.hasComposition());
                assertEquals(clear ? "" : "你", engine.completedSmartText());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void hardwareEscapeCancelsRawReadingWithEitherClearChoice() throws Exception {
        for (boolean clear : new boolean[] {false, true}) {
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareOptions(new HardwareSmartSettings.Options(false, false, false, clear, 10, false, false));
                engine.setHardwareSmartEditing(true);
                type(engine, "su", true);
                assertEquals("ㄋㄧ", engine.composingText());
                InputEngine.Result cancelled = engine.escape();
                assertEquals("", cancelled.committedText());
                assertFalse(cancelled.deleteBeforeCursor());
                assertFalse(cancelled.sendEnter());
                assertTrue(cancelled.discardComposingText());
                assertFalse(engine.hasComposition());

                // Cancelling a later raw reading must retain completed syllables.
                type(engine, "su3c", true);
                assertEquals("你", engine.completedSmartText());
                assertEquals("ㄏ", engine.readingText());
                assertUpdate(engine.escape());
                assertEquals("你", engine.completedSmartText());
                assertEquals("", engine.readingText());
                type(engine, "cl3", true);
                assertEquals("你好", engine.completedSmartText());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void hardwareEscapeClosesCandidatesBeforeClearingAndLeavesCommitsAlone() throws Exception {
        try (Fixture fixture = new Fixture();
                GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            engine.setHardwareOptions(new HardwareSmartSettings.Options(false, false, false, true, 10, false, false));
            engine.setHardwareSmartEditing(true);
            type(engine, "su3cl3", true);
            engine.openSmartCandidates();
            assertFalse(engine.displayedCandidates().isEmpty());
            assertUpdate(engine.escape());
            assertEquals("你好", engine.completedSmartText());
            assertTrue(engine.hasComposition());
            assertTrue(engine.displayedCandidates().isEmpty());
            assertTrue(engine.escape().discardComposingText());
            assertFalse(engine.hasComposition());
            assertUpdate(engine.escape());
            type(engine, "cl3", true);
            assertEquals("好", engine.enter().committedText());
            assertFalse(engine.hasComposition());
            assertUpdate(engine.escape());
            assertNull(engine.lastError());
        }
    }

    @Test public void toneOmissionShowsUnmatchedReadingOnlyInTheNextKeyboardCell() throws Exception {
        for (boolean twoRows : new boolean[]{false, true}) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareTouchSmartEditing(twoRows);
                engine.setTouchPhoneticGrid(true);
                engine.handleSoftKey("f", true);
                assertEquals("ㄑ", engine.pendingSmartReading());
                assertTrue(engine.touchSmartCells().isEmpty());
                assertFalse(engine.selectTouchSmartCell(0));
                engine.handleSoftKey("m", true);
                assertEquals(List.of("去"), engine.touchSmartCells());
                assertEquals("", engine.pendingSmartReading());
                engine.backspace();
                assertEquals("ㄑ", engine.pendingSmartReading());
                assertTrue(engine.touchSmartCells().isEmpty());
                engine.backspace();
                assertEquals("", engine.pendingSmartReading());
                for (char key : "suf".toCharArray()) engine.handleSoftKey(String.valueOf(key), true);
                assertEquals(List.of("你"), engine.touchSmartCells());
                assertEquals("ㄑ", engine.pendingSmartReading());
                assertFalse(engine.selectTouchSmartCell(1));
                engine.handleSoftKey("m", true);
                assertEquals(List.of("你", "去"), engine.touchSmartCells());
                assertEquals("", engine.pendingSmartReading());
                engine.enter();
                assertEquals("", engine.pendingSmartReading());
                assertTrue(engine.touchSmartCells().isEmpty());
            }
        }
    }

    @Test public void realJNIMapsTouchSnapshotAndOneShotHostEffects() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            type(engine, "su3cl3", false);
            assertNull(engine.lastError()); assertEquals("你好", engine.completedSmartText());
            assertEquals(List.of("你", "好"), engine.touchSmartCells());
            InputEngine.Result entered = engine.enter();
            assertEquals("你好", entered.committedText()); assertFalse(entered.sendEnter());
            assertTrue(engine.enter().sendEnter());
            assertFalse(engine.hasComposition()); assertEquals("", engine.finishCompositionForInputHandoff().committedText());
            assertTrue(engine.backspace().deleteBeforeCursor()); assertTrue(Files.isRegularFile(fixture.user));
        }
    }
    @Test public void localReadingLabelsTrackBackspaceAndShiftWithoutSendingEnter() throws Exception {
        for (boolean twoRows : new boolean[]{false, true}) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setHardwareTouchSmartEditing(twoRows);
                type(engine, "su3cl3", false);
                assertEquals(List.of("ㄋㄧˇ", "ㄏㄠˇ"), engine.localSmartReadings());
                assertFalse(engine.backspace().deleteBeforeCursor());
                assertEquals(List.of("ㄋㄧˇ"), engine.localSmartReadings());
                type(engine, "cl3", false);
                engine.space();
                assertEquals(List.of("ㄋㄧˇ", "ㄏㄠˇ", ""), engine.localSmartReadings());
                assertFalse(engine.backspace().deleteBeforeCursor());
                assertEquals(List.of("ㄋㄧˇ", "ㄏㄠˇ"), engine.localSmartReadings());
                var first = engine.enter();
                assertEquals("你好", first.committedText());
                assertFalse(first.sendEnter());
                assertTrue(engine.localSmartReadings().isEmpty());
                assertTrue(engine.enter().sendEnter());

                engine.setTouchPhoneticGrid(true);
                StringBuilder committed = new StringBuilder();
                for (int n = 0; n < 20; n++) {
                    for (char key : "su".toCharArray()) committed.append(engine.handleSoftKey(String.valueOf(key), true).committedText());
                }
                assertTrue(committed.length() > 0);
                assertEquals("su".length() * engine.touchSmartCells().size(),
                        engine.readingText().length()); // glyphs, not a frontend syllable parser
                assertEquals(engine.readingText(), String.join("", engine.localSmartReadings()));
                assertFalse(engine.backspace().deleteBeforeCursor());
                assertEquals(engine.readingText(), String.join("", engine.localSmartReadings()));
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void fourMethodsShareOneJNIAdapter() throws Exception {
        try (Fixture fixture = new Fixture()) {
            for (ChineseInputMethod method : ChineseInputMethod.values()) {
                try (GuanyinmaInputEngine engine = fixture.engine(method, text -> true)) {
                    engine.setHardwareSmartEditing(true);
                    if (method == ChineseInputMethod.SMART) { type(engine, "su3cl3", true); assertEquals("你好", engine.completedSmartText()); }
                    else if (method == ChineseInputMethod.TRADITIONAL) { type(engine, "su3", true); assertFalse(engine.displayedCandidates().isEmpty()); }
                    else { type(engine, "a", true); engine.handleHardwareSpace(); assertTrue(!engine.displayedCandidates().isEmpty() || !engine.hasComposition()); }
                    assertNull(engine.lastError()); assertEquals(method, engine.chineseInputMethod());
                }
            }
        }
    }
    @Test public void etenLayoutsUseTheSameNativeMappingForTouchAndHardware() throws Exception {
        record LayoutSample(BopomofoKeyboardLayout layout, String toned) {}
        for (var sample : List.of(new LayoutSample(BopomofoKeyboardLayout.ETEN, "ne3hz3"),
                new LayoutSample(BopomofoKeyboardLayout.ETEN26, "nejhzj"))) {
            for (boolean hardware : new boolean[] {false, true}) {
                try (Fixture fixture = new Fixture();
                        GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                    engine.setHardwareSmartEditing(hardware);
                    engine.setKeyboardLayout(sample.layout());
                    type(engine, sample.toned(), hardware);
                    assertNull(engine.lastError());
                    assertEquals("你好", engine.completedSmartText());
                    assertEquals("你好", engine.enter().committedText());
                }
                try (Fixture fixture = new Fixture();
                        GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.TRADITIONAL, text -> true)) {
                    engine.setHardwareSmartEditing(hardware);
                    engine.setKeyboardLayout(sample.layout());
                    type(engine, sample.toned().substring(0, 3), hardware);
                    assertNull(engine.lastError());
                    int candidate = engine.displayedCandidates().indexOf("你");
                    assertTrue("候選包含「你」", candidate >= 0);
                    assertEquals("你", engine.selectDisplayedCandidate(candidate).committedText());
                }
            }
        }
    }

    @Test public void etenLayoutsOmitToneInTheTouchGrid() throws Exception {
        for (var layout : List.of(BopomofoKeyboardLayout.ETEN, BopomofoKeyboardLayout.ETEN26)) {
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setKeyboardLayout(layout);
                engine.setTouchPhoneticGrid(true);
                for (char key : "nehz".toCharArray()) engine.handleSoftKey(String.valueOf(key), true);
                assertNull(engine.lastError());
                assertTrue(engine.hasPendingPhoneticReading());
                assertEquals(List.of("你", "好"), engine.touchSmartCells());
                assertEquals("你好", engine.enter().committedText());
            }
        }
    }

    @Test public void pinyinUsesNativeTouchAndHardwareReadingAndSelection() throws Exception {
        for (boolean hardware : new boolean[]{false, true}) {
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setKeyboardLayout(BopomofoKeyboardLayout.HANYU_PINYIN);
                type(engine, "nu", hardware);
                assertEquals("nu", engine.readingText());
                engine.backspace();
                assertEquals("n", engine.readingText());
                type(engine, "i3hao3", hardware);
                assertEquals("你好", engine.completedSmartText());
                assertEquals("你好", engine.enter().committedText());
                assertNull(engine.lastError());
            }
        }
        try (Fixture fixture = new Fixture();
                GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.TRADITIONAL, text -> true)) {
            engine.setKeyboardLayout(BopomofoKeyboardLayout.HANYU_PINYIN);
            type(engine, "zhong", false);
            assertEquals("zhong", engine.readingText());
            engine.handleSoftKey("SPACE");
            int candidate = engine.displayedCandidates().indexOf("中");
            assertTrue("First-tone Pinyin candidate 中 must be available", candidate >= 0);
            assertEquals("中", engine.selectDisplayedCandidate(candidate).committedText());
            assertNull(engine.lastError());
        }
    }

    @Test public void touchOmitToneRoutesBothLayoutsWithoutCommittingGuesses() throws Exception {
        for (BopomofoKeyboardLayout layout : List.of(
                BopomofoKeyboardLayout.STANDARD, BopomofoKeyboardLayout.HANYU_PINYIN)) {
            boolean pinyin = layout == BopomofoKeyboardLayout.HANYU_PINYIN;
            String untoned = pinyin ? "nihao" : "sucl";
            try (Fixture fixture = new Fixture();
                    GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
                engine.setKeyboardLayout(layout);
                type(engine, untoned, false);
                assertFalse(engine.showsPhoneticSuggestions());
                assertFalse(engine.hasPendingPhoneticReading());
                engine.reset();

                for (char key : untoned.toCharArray()) {
                    assertEquals("", engine.handleSoftKey(String.valueOf(key), true).committedText());
                }
                assertTrue(engine.hasPendingPhoneticReading());
                assertTrue(engine.showsPhoneticSuggestions());
                assertEquals("", engine.completedSmartText());
                engine.backspace();
                assertFalse(engine.displayedCandidates().contains("你好"));
                engine.handleSoftKey(untoned.substring(untoned.length() - 1), true);
                int candidate = engine.displayedCandidates().indexOf("你好");
                assertTrue(engine.displayedCandidates().toString(), candidate >= 0);
                assertEquals("", engine.selectDisplayedCandidate(candidate).committedText());
                assertFalse(engine.hasPendingPhoneticReading());
                assertEquals("你好", engine.completedSmartText());
                assertEquals("你好", engine.enter().committedText());

                for (char key : (pinyin ? "ni3hao3" : "su3cl3").toCharArray()) {
                    engine.handleSoftKey(String.valueOf(key), true);
                }
                assertEquals("你好", engine.completedSmartText());
                assertEquals("你好", engine.enter().committedText());

                engine.handleSoftKey(untoned.substring(0, 1), true);
                assertTrue(engine.hasPendingPhoneticReading());
                InputEngine.Result unfinished = engine.enter();
                assertEquals("", unfinished.committedText());
                assertFalse(unfinished.sendEnter());
                assertTrue(engine.hasPendingPhoneticReading());
                assertEquals("", engine.handleSoftKey("MODE").committedText());
                assertFalse(engine.hasPendingPhoneticReading());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void splitPunctuationUsesTheExistingTouchCommitFlow() throws Exception {
        for (String mark : KeyboardLayoutGeometry.SPLIT_PUNCTUATION) {
            for (var method : ChineseInputMethod.values()) {
                try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(method, text -> true)) {
                    if (method == ChineseInputMethod.SMART) type(engine, "su3", false);
                    assertEquals((method == ChineseInputMethod.SMART ? "你" : "") + mark,
                            engine.handleSoftKey(mark).committedText());
                    assertFalse(engine.hasComposition());
                    assertNull(engine.lastError());
                    assertEquals("", engine.finishCompositionForInputHandoff().committedText());
                }
            }
        }
    }
    @Test public void hostEffectsBlockNewEventsUntilOriginalConnectionAcknowledges() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            type(engine, "su3", false);
            assertFalse(engine.displayedCandidates().isEmpty());
            String expected = engine.displayedCandidates().get(0);
            assertEquals(expected, engine.selectDisplayedCandidate(0).committedText());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertNotNull(engine.coreError());
            assertEquals("", engine.handleSoftKey("s").committedText());
            assertNotNull(engine.coreError()); assertFalse(engine.hasComposition());
            engine.acknowledgeHostEffects();
            assertEquals("", engine.handleSoftKey("s").committedText());
            assertEquals("ㄋ", engine.readingText()); assertNull(engine.coreError());
        }
    }

    private static void assertUpdate(InputEngine.Result result) {
        assertEquals("", result.committedText());
        assertFalse(result.deleteBeforeCursor());
        assertFalse(result.sendEnter());
        assertFalse(result.discardComposingText());
    }

    @Test public void closeTouchCandidatesPreservesSelectedTextAndReturnsToEditableTail() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            assertUpdate(engine.setChineseInputMethod(ChineseInputMethod.SMART));
            type(engine, "su3cl3", false);
            assertTrue(engine.selectTouchSmartCell(0));
            int correction = engine.displayedCandidates().indexOf("妳");
            assertTrue("The correction fixture must be available", correction >= 0);
            assertUpdate(engine.selectDisplayedCandidate(correction));
            assertEquals("妳好", engine.completedSmartText());
            TouchSmartHostTextState host = new TouchSmartHostTextState();
            host.update(engine.completedSmartText(), "");
            assertTrue(engine.selectTouchSmartCell(0));
            List<String> firstPage = List.copyOf(engine.displayedCandidates());
            assertTrue(engine.pageCount() > 1);
            engine.changePage(1);
            assertEquals(1, engine.page());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertEquals("妳好", engine.completedSmartText());
            assertTrue(engine.displayedCandidates().isEmpty());
            assertFalse(engine.isShowingSmartCandidates());
            assertEquals(0, engine.page());
            assertEquals(0, engine.pageCount());
            assertTrue(host.update(engine.completedSmartText(), "").isEmpty());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertTrue(engine.selectTouchSmartCell(0));
            assertEquals(firstPage, engine.displayedCandidates());
            assertUpdate(engine.closeTouchSmartCandidates());
            int beforeCount = engine.touchSmartEditableCount();
            assertUpdate(engine.backspace());
            assertEquals(beforeCount - 1, engine.touchSmartEditableCount());
            assertEquals("妳", engine.completedSmartText());
            assertEquals(new TouchSmartHostTextState.Edit(1, ""), host.update(engine.completedSmartText(), ""));
            assertNull(engine.coreError());
        }
    }

    @Test public void closeTouchCandidatesKeepsPendingReadingAndLeavesOtherModesUnchanged() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            type(engine, "su3cl", false);
            assertEquals("你ㄏㄠ", engine.composingText());
            assertEquals("ㄏㄠ", engine.readingText());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertEquals("你ㄏㄠ", engine.composingText());
            assertEquals("ㄏㄠ", engine.readingText());
            assertUpdate(engine.backspace());
            assertEquals("你ㄏ", engine.composingText());
            type(engine, "l3", false);
            assertEquals("你好", engine.completedSmartText());
            assertEquals("你好", engine.handleSoftKey("EMOJI").committedText());
            assertFalse(engine.displayedCandidates().isEmpty());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertTrue(engine.displayedCandidates().isEmpty());
            assertFalse(engine.hasComposition());
            assertNull(engine.lastError());
        }
        for (ChineseInputMethod method : ChineseInputMethod.values()) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(method, text -> true)) {
                boolean hardware = method == ChineseInputMethod.SMART;
                if (hardware) engine.setHardwareSmartEditing(true);
                type(engine, method.isTable() ? "a" : "su3", hardware);
                if (hardware) engine.openSmartCandidates();
                assertFalse(engine.isTouchSmartComposition());
                String reading = engine.readingText(), composing = engine.composingText();
                List<String> candidates = List.copyOf(engine.displayedCandidates());
                int page = engine.page();
                assertUpdate(engine.closeTouchSmartCandidates());
                assertEquals(reading, engine.readingText());
                assertEquals(composing, engine.composingText());
                assertEquals(candidates, engine.displayedCandidates());
                assertEquals(page, engine.page());
                assertNull(engine.lastError());
            }
        }
    }

    @Test public void closeTouchCandidatesCannotBackspaceAnEvictedPrefix() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            assertUpdate(engine.setChineseInputMethod(ChineseInputMethod.SMART));
            TouchSmartHostTextState host = new TouchSmartHostTextState();
            String document = "", evictedPrefix = "";
            for (int syllable = 0; syllable <= InputEngine.TOUCH_SMART_EDITABLE_LIMIT; syllable++) {
                for (char key : "su3".toCharArray()) {
                    InputEngine.Result result = engine.handleSoftKey(String.valueOf(key));
                    TouchSmartHostTextState.Edit edit = host.update(engine.completedSmartText(), result.committedText());
                    document = document.substring(0, document.length() - edit.deleteCount()) + edit.insertion();
                    evictedPrefix += result.committedText();
                    engine.acknowledgeHostEffects();
                }
                if (syllable == InputEngine.TOUCH_SMART_EDITABLE_LIMIT - 1) assertTrue(evictedPrefix.isEmpty());
            }
            assertFalse(evictedPrefix.isEmpty());
            int retained = engine.touchSmartEditableCount();
            assertTrue(retained > 0 && retained <= InputEngine.TOUCH_SMART_EDITABLE_LIMIT);
            assertEquals(evictedPrefix + engine.completedSmartText(), document);
            assertTrue(engine.selectTouchSmartCell(0));
            assertFalse(engine.displayedCandidates().isEmpty());
            assertUpdate(engine.closeTouchSmartCandidates());
            assertTrue(host.update(engine.completedSmartText(), "").isEmpty());
            for (int remaining = retained; remaining > 0; remaining--) {
                InputEngine.Result result = engine.backspace();
                assertUpdate(result);
                TouchSmartHostTextState.Edit edit = host.update(engine.completedSmartText(), result.committedText());
                document = document.substring(0, document.length() - edit.deleteCount()) + edit.insertion();
                engine.acknowledgeHostEffects();
                assertEquals(remaining - 1, engine.touchSmartEditableCount());
                assertTrue(document.startsWith(evictedPrefix));
            }
            assertEquals(evictedPrefix, document);
            assertTrue(host.editableText().isEmpty());
            assertFalse(engine.hasComposition());
            assertNull(engine.coreError());
        }
    }

    @Test public void keyboardHideCommitsCompletedSmartTextAndCancelsPendingReadingOnlyOnce() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            type(engine, "su3cl3su", false);
            assertEquals("你好", engine.completedSmartText());
            assertEquals("ㄋㄧ", engine.readingText());
            assertEquals("你好", engine.finishCompositionForKeyboardHide().committedText());
            assertFalse(engine.hasComposition()); assertNull(engine.lastError());
            assertEquals("", engine.finishCompositionForKeyboardHide().committedText());
        }
    }

    @Test public void keyboardHideDistinguishesCompletedTraditionalCandidatesFromPendingReading() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.TRADITIONAL, text -> true)) {
            type(engine, "su3", false); assertTrue(engine.displayedCandidates().size() > 1);
            engine.moveHighlight(1); String selected = engine.displayedCandidates().get(engine.highlightedIndex());
            assertEquals(selected, engine.finishCompositionForKeyboardHide().committedText());
            assertFalse(engine.hasComposition()); assertNull(engine.lastError());
            type(engine, "su", false); assertEquals("ㄋㄧ", engine.readingText());
            assertTrue(engine.displayedCandidates().isEmpty());
            InputEngine.Result cancelled = engine.finishCompositionForKeyboardHide();
            assertEquals("", cancelled.committedText()); assertTrue(cancelled.discardComposingText());
            assertFalse(engine.hasComposition()); assertNull(engine.lastError());
        }
    }

    @Test public void keyboardHideDiscardsUnselectedTableRootsWithoutChoosingAPreview() throws Exception {
        for (var method : List.of(ChineseInputMethod.CANGJIE, ChineseInputMethod.SIMPLEX)) {
            try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(method, text -> true)) {
                type(engine, "a", false); assertTrue(engine.hasComposition());
                InputEngine.Result cancelled = engine.finishCompositionForKeyboardHide();
                assertEquals("", cancelled.committedText()); assertTrue(cancelled.discardComposingText());
                assertFalse(engine.hasComposition()); assertNull(engine.lastError());
                assertEquals("", engine.finishCompositionForKeyboardHide().committedText());
            }
        }
    }

    @Test public void keyboardHideRetainsOneHostEffectUntilAcknowledgedAndNeverReplaysIt() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            type(engine, "su3", false);
            String selected = engine.displayedCandidates().get(engine.highlightedIndex());
            assertEquals(selected, engine.finishCompositionForKeyboardHide().committedText());
            assertEquals("", engine.finishCompositionForKeyboardHide().committedText());
            assertNotNull(engine.coreError());
            assertEquals("", engine.handleSoftKey("s").committedText());
            engine.acknowledgeHostEffects();
            assertEquals("", engine.finishCompositionForKeyboardHide().committedText());
            assertEquals("", engine.handleSoftKey("s").committedText());
            assertEquals("ㄋ", engine.readingText()); assertNull(engine.coreError());
        }
    }

    @Test public void keyboardHideKeepsTheRetainedSnapshotAfterNativeFailureWithoutReplayingText() throws Exception {
        try (Fixture fixture = new Fixture()) {
            boolean[] fail = {false};
            try (GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> {
                if (fail[0]) throw new IllegalStateException("font service failed");
                return true;
            })) {
                // A different pending reading avoids reusing the already checked
                // glyphs for 你/好 and must reach the failing font callback.
                type(engine, "su3cl35j/", false);
                String completed = engine.completedSmartText(), reading = engine.readingText();
                fail[0] = true;
                assertEquals("", engine.handleSoftKey("3").committedText());
                assertNotNull(engine.lastError());
                for (int attempt = 0; attempt < 2; attempt++) {
                    InputEngine.Result result = engine.finishCompositionForKeyboardHide();
                    assertEquals("", result.committedText());
                    assertFalse("Retained composition must not be discarded on error", result.discardComposingText());
                    assertEquals(completed, engine.completedSmartText());
                    assertEquals(reading, engine.readingText());
                    assertTrue(engine.hasComposition()); assertNotNull(engine.lastError());
                }
            }
        }
    }
    @Test public void newHostAbandonsUnacknowledgedEffectsWithoutReplay() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            engine.handleSoftKey("SHIFT"); assertEquals("a", engine.handleSoftKey("a").committedText());
            engine.abandonHostEffects();
            assertFalse(engine.hasComposition());
            assertEquals("", engine.finishCompositionForInputHandoff().committedText());
            assertEquals("", engine.handleSoftKey("s").committedText()); assertEquals("ㄋ", engine.readingText());
            engine.close(); engine.close();
            assertThrows(IllegalStateException.class, () -> engine.handleSoftKey("a"));
        }
    }
    @Test public void modeAndWidthRemainFrontendStateAcrossHostChanges() throws Exception {
        try (Fixture fixture = new Fixture(); HostInputEngine engine = fixture.facade()) {
            engine.toggleHardwareWidth(); engine.handleSoftKey("SHIFT");
            assertTrue(engine.isTemporaryEnglish()); assertTrue(engine.isHardwareFullWidth());
            engine.abandonHostEffects();
            assertTrue(engine.isTemporaryEnglish()); assertTrue(engine.isHardwareFullWidth());
            assertEquals("a", engine.handleSoftKey("a").committedText());
            assertEquals(InputEngine.InputMode.BOPOMOFO, engine.inputMode());
            engine.acknowledgeHostEffects(); assertEquals("１", engine.commitHardwareLiteral('1').committedText());
        }
    }
    @Test public void temporaryEnglishModeKeyLocksEnglishAndProfilesMapExplicitly() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.SMART, text -> true)) {
            engine.handleSoftKey("SHIFT"); engine.handleSoftKey("MODE");
            assertEquals(InputEngine.InputMode.ENGLISH, engine.inputMode()); assertFalse(engine.isTemporaryEnglish());
            assertEquals("a", engine.handleSoftKey("a").committedText()); assertEquals(InputEngine.InputMode.ENGLISH, engine.inputMode());
            engine.toggleHardwareLanguage(); engine.setHardwareSmartEditing(false); type(engine, "su3cl3", false);
            assertTrue(engine.isTouchSmartComposition()); assertEquals(-1, engine.smartCompositionCursor());
            engine.setHardwareTouchSmartEditing(false); engine.prepareForHardwareInput();
            assertFalse(engine.isTouchSmartComposition()); assertTrue(engine.smartCompositionCursor() >= 0);
            int desktopCursor = engine.smartCompositionCursor();
            engine.setHardwareTouchSmartEditing(true); engine.prepareForHardwareInput();
            assertNotNull(engine.lastError());
            assertFalse(engine.isTouchSmartComposition());
            assertEquals("你好", engine.completedSmartText());
            assertEquals(desktopCursor, engine.smartCompositionCursor());
            assertEquals("desktop", new JSONObject(engine.snapshotJSON()).getString("profile"));

            assertEquals("你好", engine.finishCompositionForInputHandoff().committedText());
            assertNull(engine.lastError()); assertFalse(engine.hasComposition());
            assertEquals("", engine.finishCompositionForInputHandoff().committedText());
            engine.setHardwareTouchSmartEditing(true); engine.prepareForHardwareInput();
            assertNull(engine.lastError()); assertTrue(engine.isTouchSmartComposition());
            type(engine, "su3cl3", true);
            assertNull(engine.lastError()); assertEquals("你好", engine.completedSmartText());
            assertEquals(-1, engine.smartCompositionCursor());
            engine.setUseBigrams(false);
            JSONObject state = new JSONObject(engine.snapshotJSON());
            assertEquals("touch", state.getString("profile"));
            assertFalse(state.getJSONObject("smart_options").getBoolean("use_bigrams"));
            assertFalse(state.getJSONObject("learning").getBoolean("bigrams"));
            assertTrue(state.getJSONObject("smart_options").getBoolean("shift_at_limit"));
        }
    }
    @Test public void nativeGlyphFilteringKeepsDisplayedSelectionIndices() throws Exception {
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.CANGJIE, text -> !text.equals("夭"))) {
            TableInputOptions options = new TableInputOptions(ChineseInputMethod.CANGJIE);
            options.composeWhileTyping = true; options.prefixCandidates = true;
            engine.setTableOptions(options); type(engine, "hk", false);
            assertNull(engine.lastError()); assertFalse(engine.displayedCandidates().isEmpty()); assertFalse(engine.displayedCandidates().contains("夭"));
            String selected = engine.displayedCandidates().get(0); assertEquals(selected, engine.selectDisplayedCandidate(0).committedText());
        }
    }
    @Test public void independentRustStoreAndResetNeverImportOrOverwriteJavaData() throws Exception {
        try (Fixture fixture = new Fixture()) {
            Path legacy = fixture.directory.resolve("UserPhrase.db"); byte[] original = "Java source remains untouched".getBytes(StandardCharsets.UTF_8); Files.write(legacy, original);
            try (GuanyinmaNative session = GuanyinmaNative.open(fixture.model,
                    new JSONObject().put("user_database", fixture.user.toString()).toString(), text -> true)) {
                session.apply(new JSONObject().put("type", "add_user_phrase").put("qstring", "0_0_").put("text", "士事").toString());
                assertEquals(1, new JSONObject(session.userData()).getJSONObject("data").getJSONArray("phrases").length());
                GuanyinmaInputEngine.resetLearning(fixture.model, fixture.user.toString());
                assertEquals(1, new JSONObject(session.userData()).getJSONObject("data").getJSONArray("phrases").length());
            }
            assertArrayEquals(original, Files.readAllBytes(legacy));
        }
    }
    @Test public void missingRustModelFailsWithoutCreatingAnotherEngineOrUserData() throws Exception {
        try (Fixture fixture = new Fixture()) {
            assertThrows(RuntimeException.class, () -> new HostInputEngine(
                    fixture.directory.resolve("missing.db").toString(), fixture.user.toString(),
                    ChineseInputMethod.SMART, BopomofoKeyboardLayout.STANDARD,
                    new TableInputOptions(ChineseInputMethod.SMART), false, true, text -> true));
            assertFalse(Files.exists(fixture.user));
        }
    }
    @Test public void fatalNativeFailureCannotReplayStateAtNewHostBoundary() throws Exception {
        try (Fixture fixture = new Fixture()) {
            boolean[] fail = {false};
            try (HostInputEngine engine = new HostInputEngine(fixture.model, fixture.user.toString(),
                    ChineseInputMethod.SMART, BopomofoKeyboardLayout.STANDARD,
                    new TableInputOptions(ChineseInputMethod.SMART), false, true, text -> {
                        if (fail[0]) throw new IllegalStateException("font service failed");
                        return true;
                    })) {
                type(engine, "su", false); assertEquals("ㄋㄧ", engine.readingText());
                fail[0] = true;
                assertEquals("", engine.handleSoftKey("3").committedText());
                assertNotNull(engine.coreError());
                // The service closes a session when this boundary cannot reset;
                // it must never receive a successful result carrying old text.
                assertThrows(IllegalStateException.class, engine::abandonHostEffects);
            }
        }
    }
    @Test public void sqliteWriterFailurePreservesReadingCandidatesAndErrorUntilSuccessfulRetry() throws Exception {
        String python = System.getProperty("keykey.guanyinma.python"); Assume.assumeNotNull(python);
        try (Fixture fixture = new Fixture(); GuanyinmaInputEngine engine = fixture.engine(ChineseInputMethod.CANGJIE, text -> true)) {
            type(engine, "hk", true); engine.handleHardwareSpace(); assertTrue(engine.displayedCandidates().size() > 1); engine.moveHighlight(1);
            String reading = engine.readingText(), expected = engine.displayedCandidates().get(engine.highlightedIndex()); List<String> candidates = List.copyOf(engine.displayedCandidates());
            String script = "import sqlite3,sys\nc=sqlite3.connect(sys.argv[1],timeout=1)\nc.execute('BEGIN IMMEDIATE')\nprint('LOCKED',flush=True)\nsys.stdin.buffer.read(1)\nc.rollback()\nc.close()\n";
            Process locker = new ProcessBuilder(python, "-u", "-c", script, fixture.user.toString()).redirectErrorStream(true).start();
            try (BufferedReader output = new BufferedReader(new InputStreamReader(locker.getInputStream(), StandardCharsets.UTF_8))) {
                String ready = CompletableFuture.supplyAsync(() -> { try { return output.readLine(); } catch (Exception error) { throw new IllegalStateException(error); } }).get(10, TimeUnit.SECONDS);
                assertEquals("LOCKED", ready);
                assertEquals("", engine.finishCompositionForInputHandoff().committedText()); assertNotNull(engine.lastError());
                assertEquals(reading, engine.readingText()); assertEquals(candidates, engine.displayedCandidates());
                assertEquals("", engine.handleSoftKey("SYMBOL").committedText()); assertNotNull(engine.lastError()); assertEquals(candidates, engine.displayedCandidates());
                locker.getOutputStream().write('x'); locker.getOutputStream().flush(); assertTrue(locker.waitFor(10, TimeUnit.SECONDS)); assertEquals(0, locker.exitValue());
                assertEquals(expected, engine.finishCompositionForInputHandoff().committedText()); assertNull(engine.lastError());
                assertFalse(engine.hasComposition()); assertEquals("", engine.finishCompositionForInputHandoff().committedText());
            } finally { if (locker.isAlive()) { locker.destroyForcibly(); locker.waitFor(10, TimeUnit.SECONDS); } }
        }
    }
}
