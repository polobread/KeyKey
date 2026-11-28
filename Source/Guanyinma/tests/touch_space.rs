//! Touch Space C: final first tone, real composing spaces and source readings.
//! Copyright (c) 2026 Chui-Ping Cheng. MIT License.
mod support;
use guanyinma::bopomofo::BopomofoLayout;
use guanyinma::{
    BehaviorProfile, InputMethod, InputOperation, InputSession, Key, SessionConfig,
    SessionSnapshot, SmartOptions,
};

fn session(layout: BopomofoLayout) -> InputSession {
    let mut input = InputSession::open(
        support::model_path(),
        SessionConfig {
            method: InputMethod::Smart,
            profile: BehaviorProfile::Touch,
            layout,
            smart: SmartOptions {
                space_opens_candidates: false,
                shift_at_limit: true,
                selection_returns_to_end: true,
                max_completed_syllables: 12,
                ..Default::default()
            },
            ..Default::default()
        },
    )
    .unwrap();
    input
        .apply(InputOperation::SetTouchPhoneticGrid { enabled: true })
        .unwrap();
    input
}
fn type_keys(input: &mut InputSession, keys: &str) -> SessionSnapshot {
    let mut result = input.snapshot();
    for ch in keys.chars() {
        result = input
            .apply(InputOperation::TouchPhonetic {
                text: ch.to_string(),
            })
            .unwrap();
    }
    result
}
fn key(input: &mut InputSession, key: Key) -> SessionSnapshot {
    input.apply(InputOperation::key(key)).unwrap()
}
fn choose(input: &mut InputSession, text: &str) -> SessionSnapshot {
    let view = input.snapshot();
    let index = view
        .candidates
        .iter()
        .position(|candidate| candidate == text)
        .unwrap();
    input
        .apply(InputOperation::Page {
            delta: (index / view.page_size) as i32,
        })
        .unwrap();
    input
        .apply(InputOperation::Select {
            index: index % view.page_size,
        })
        .unwrap()
}

fn assert_first_tone_candidates(input: &mut InputSession, index: usize, reading: &str) {
    let query = guanyinma::reading_codec::encode_reading(reading, &Default::default())
        .unwrap()
        .qstring;
    let database = guanyinma::ModelDatabase::open(support::model_path()).unwrap();
    let allowed = database.unigrams(&query).unwrap();
    let view = input
        .apply(InputOperation::OpenCandidates { index })
        .unwrap();
    assert!(!view.candidates.is_empty());
    assert!(view
        .candidates
        .iter()
        .all(|text| allowed.iter().any(|row| &row.current == text)));
}

#[test]
fn space_only_specifies_the_last_first_tone_and_retains_earlier_untouched_tones() {
    let mut input = session(BopomofoLayout::Standard);
    let original = type_keys(&mut input, "ejo2u/u.cp2jia8");
    assert_eq!(
        original.local_readings,
        ["ㄍㄨㄟ", "ㄉㄧㄥ", "ㄧㄡ", "ㄏㄣ", "ㄉㄨㄛ", "ㄇㄚ"]
    );
    let first = key(&mut input, Key::Space);
    assert!(original.phonetic_space_first_tone);
    assert!(!first.phonetic_space_first_tone);
    assert_eq!(first.local_readings, original.local_readings);
    assert!(first.effects.commit.is_empty() && first.candidates.is_empty());
    assert_first_tone_candidates(&mut input, 5, "ㄇㄚ");
    choose(&mut input, "媽");
    let second = key(&mut input, Key::Space);
    assert_eq!(second.composition, "規定有很多媽 ");
    assert_eq!(
        second.local_readings,
        ["ㄍㄨㄟ", "ㄉㄧㄥ", "ㄧㄡ", "ㄏㄣ", "ㄉㄨㄛ", "ㄇㄚ", ""]
    );
    assert!(second.effects.commit.is_empty());
    input
        .apply(InputOperation::OpenCandidates { index: 1 })
        .unwrap();
    assert!(input.snapshot().candidates.iter().any(|text| text == "丁"));
    choose(&mut input, "丁");
    assert_eq!(input.snapshot().local_readings, second.local_readings);
    key(&mut input, Key::Backspace);
    assert_eq!(input.snapshot().local_readings, original.local_readings);
    assert_eq!(key(&mut input, Key::Return).effects.commit, "規丁有很多媽");
    assert!(input.snapshot().local_readings.is_empty());
}

#[test]
fn explicit_final_tones_insert_space_once_and_preserve_earlier_tone_freedom() {
    for (tone, display) in [('6', "ˊ"), ('3', "ˇ"), ('4', "ˋ"), ('7', "˙")] {
        let mut input = session(BopomofoLayout::Standard);
        let before = type_keys(&mut input, &format!("ejo2u/u.cp2jia8{tone}"));
        let spaced = key(&mut input, Key::Space);
        assert!(spaced.composition.ends_with(' '));
        assert!(spaced.effects.commit.is_empty());
        assert_eq!(&spaced.local_readings[..5], &before.local_readings[..5]);
        assert_eq!(spaced.local_readings[5], format!("ㄇㄚ{display}"));
        assert_eq!(spaced.local_readings[6], "");
        input
            .apply(InputOperation::OpenCandidates { index: 1 })
            .unwrap();
        let changed = choose(&mut input, "丁");
        assert_eq!(changed.local_readings, spaced.local_readings);
        assert!(key(&mut input, Key::Space).composition.ends_with("  "));
    }
}

#[test]
fn all_touch_layouts_keep_per_syllable_sources_through_space_and_selection() {
    for (layout, keys, labels) in [
        (BopomofoLayout::Standard, "sucl", ["ㄋㄧ", "ㄏㄠ"]),
        (BopomofoLayout::Hsu, "nehw", ["ne", "hw"]),
        (BopomofoLayout::HanyuPinyin, "nihao", ["ni", "hao"]),
        (BopomofoLayout::ETen, "nehz", ["ㄋㄧ", "ㄏㄠ"]),
        (BopomofoLayout::ETen26, "nehz", ["ne", "hz"]),
    ] {
        let mut input = session(layout);
        let original = type_keys(&mut input, keys);
        assert_eq!(original.local_readings, labels, "{layout:?}");
        assert_eq!(key(&mut input, Key::Space).local_readings, labels);
        let spaced = key(&mut input, Key::Space);
        assert!(spaced.composition.ends_with(' '));
        assert_eq!(&spaced.local_readings[..2], &labels);
        input
            .apply(InputOperation::OpenCandidates { index: 0 })
            .unwrap();
        choose(&mut input, "妳");
        assert_eq!(input.snapshot().local_readings, spaced.local_readings);
    }
}

#[test]
fn unfinished_tail_is_visible_and_space_does_not_accept_an_incomplete_reading() {
    let mut input = session(BopomofoLayout::HanyuPinyin);
    let before = type_keys(&mut input, "nihaozh");
    assert_eq!(before.local_readings, ["ni", "hao", "zh"]);
    let rejected = key(&mut input, Key::Space);
    assert!(rejected.effects.beep && rejected.effects.commit.is_empty());
    assert_eq!(rejected.reading, before.reading);
    assert_eq!(rejected.local_readings, before.local_readings);
    type_keys(&mut input, "ong");
    assert_eq!(
        key(&mut input, Key::Space).local_readings,
        ["ni", "hao", "zhong"]
    );
    assert!(key(&mut input, Key::Space).composition.ends_with(' '));
}

#[test]
fn first_tone_can_be_erased_before_materialization_and_spaces_stay_editable() {
    let mut input = session(BopomofoLayout::Standard);
    type_keys(&mut input, "a8");
    assert!(!key(&mut input, Key::Space).phonetic_space_first_tone);
    assert_first_tone_candidates(&mut input, 0, "ㄇㄚ");
    choose(&mut input, "媽");
    let undone = key(&mut input, Key::Backspace);
    assert_eq!(undone.reading, "ㄇㄚ");
    input
        .apply(InputOperation::OpenCandidates { index: 0 })
        .unwrap();
    choose(&mut input, "嗎");
    assert_eq!(key(&mut input, Key::Space).composition, "嗎 ");
    assert_eq!(key(&mut input, Key::Space).composition, "嗎  ");
    key(&mut input, Key::Backspace);
    assert_eq!(key(&mut input, Key::Return).effects.commit, "嗎 ");
}

#[test]
fn source_labels_and_spaces_survive_the_existing_eleven_twelve_boundary() {
    let mut input = session(BopomofoLayout::Standard);
    let mut committed = String::new();
    for _ in 0..14 {
        for ch in "su".chars() {
            let view = input
                .apply(InputOperation::TouchPhonetic {
                    text: ch.to_string(),
                })
                .unwrap();
            committed.push_str(&view.effects.commit);
        }
    }
    committed.push_str(&key(&mut input, Key::Space).effects.commit);
    let spaced = key(&mut input, Key::Space);
    committed.push_str(&spaced.effects.commit);
    assert!(spaced
        .local_readings
        .iter()
        .all(|reading| reading == "ㄋㄧ" || reading.is_empty()));
    assert_eq!(spaced.local_readings.len(), spaced.readings.len());
    committed.push_str(&key(&mut input, Key::Return).effects.commit);
    assert_eq!(committed.chars().count(), 15);
    assert!(committed.ends_with(' '));
    assert_eq!(committed.matches('你').count(), 13);
}

#[test]
fn removing_a_space_preserves_explicit_choices_on_both_sides_in_both_profiles() {
    for profile in [BehaviorProfile::Touch, BehaviorProfile::Desktop] {
        for deletion in [Key::Backspace, Key::Delete] {
            let mut input = session(BopomofoLayout::Standard);
            input.apply(InputOperation::SetProfile { profile }).unwrap();
            for ch in "a8".chars() {
                input.apply(InputOperation::character(ch)).unwrap();
            }
            key(&mut input, Key::Space);
            input
                .apply(InputOperation::OpenCandidates { index: 0 })
                .unwrap();
            choose(&mut input, "媽");
            input
                .apply(InputOperation::DirectText { text: " ".into() })
                .unwrap();
            for ch in "su3".chars() {
                input.apply(InputOperation::character(ch)).unwrap();
            }
            input
                .apply(InputOperation::OpenCandidates { index: 2 })
                .unwrap();
            choose(&mut input, "妳");
            assert_eq!(input.snapshot().composition, "媽 妳");
            input
                .apply(InputOperation::SetCursor {
                    index: if matches!(deletion, Key::Backspace) {
                        2
                    } else {
                        1
                    },
                })
                .unwrap();
            assert_eq!(
                key(&mut input, deletion).composition,
                "媽妳",
                "{profile:?} {deletion:?}"
            );
            assert_eq!(key(&mut input, Key::Return).effects.commit, "媽妳");
        }
    }
}
