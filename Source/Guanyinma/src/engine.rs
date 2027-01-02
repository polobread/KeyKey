//! Shared phonetic, Smart Mandarin and table-input sessions.
//!
//! Copyright (c) 2026 Chui-Ping Cheng. MIT License.
//! Behavior follows the macOS OpenVanilla modules; the original mobile engines
//! supplied reference implementations of the platform-neutral operation shape.
//! State transitions port the OpenVanilla TraditionalMandarin/Generic behavior.
//! Original portions: Copyright (c) 2004-2010 the OpenVanilla Project (MIT).
//! Original MIT attribution: LICENSES/Formosa-OpenVanilla-NOTICES.txt.
//! The shared model remains read-only; validated user deltas use a separate store.

use crate::bopomofo::{BopomofoLayout, BopomofoReading, BopomofoSyllable};
use crate::candidate_filter::CandidateFilter;
use crate::database::{DatabaseError, ModelDatabase, Table, Unigram};
use crate::learning::LearningOptions;
use crate::phonetic_suggestions::{
    character_choices, exact_toned_syllable, phonetic_display, suggestions,
    suggestions_with_choices, syllable_queries, PhoneticChoice, PhoneticChunk, PhoneticSuggestion,
    PhoneticSyllable,
};
use crate::smart::{MarkedPhrase, PhoneticWordInput, SmartOptions, SmartState};
use crate::table::{self, PunctuationStyle, TableQueryOptions, TableWildcards};
use crate::user_archive::UserArchive;
use crate::user_store::{SaveOutcome, UserChange, UserSnapshot, UserStore};
use crate::walker::{SmartCandidate, SmartSegment};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::fmt;
use std::path::Path;

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum InputMethod {
    #[default]
    Traditional,
    Smart,
    Cangjie,
    Simplex,
}
impl InputMethod {
    fn table(self) -> Table {
        match self {
            Self::Traditional | Self::Smart => Table::Traditional,
            Self::Cangjie => Table::Cangjie,
            Self::Simplex => Table::Simplex,
        }
    }
    fn maximum(self) -> usize {
        if self == Self::Simplex {
            2
        } else {
            5
        }
    }
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BehaviorProfile {
    #[default]
    Desktop,
    Touch,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct TableOptions {
    pub realtime: bool,
    pub prefix: bool,
    pub clear_on_error: bool,
    pub query_at_maximum: bool,
    pub learn_selection: bool,
    pub punctuation: PunctuationStyle,
    pub maximum_radical_length: Option<usize>,
    pub space_as_first_selection_key: bool,
    pub space_commits_first_on_single_page: Option<bool>,
    pub wildcards: Option<TableWildcards>,
}
impl Default for TableOptions {
    fn default() -> Self {
        Self {
            realtime: false,
            prefix: false,
            clear_on_error: true,
            query_at_maximum: false,
            learn_selection: true,
            punctuation: PunctuationStyle::Original,
            maximum_radical_length: None,
            space_as_first_selection_key: false,
            space_commits_first_on_single_page: None,
            wildcards: None,
        }
    }
}
impl TableOptions {
    pub fn simplex() -> Self {
        Self {
            query_at_maximum: true,
            learn_selection: false,
            clear_on_error: false,
            ..Self::default()
        }
    }
    fn validate(&self) -> Result<(), EngineError> {
        if self
            .maximum_radical_length
            .is_some_and(|size| !(1..=128).contains(&size))
        {
            return Err(EngineError::InvalidInput(
                "maximum radical length must be between 1 and 128".into(),
            ));
        }
        if let Some(wildcards) = self.wildcards {
            if [wildcards.one, wildcards.many]
                .into_iter()
                .flatten()
                .any(|key| !key.is_ascii() || key.is_ascii_control() || key == ' ')
            {
                return Err(EngineError::InvalidInput(
                    "wildcard symbols must be printable non-space ASCII".into(),
                ));
            }
        }
        Ok(())
    }
    fn maximum(self, method: InputMethod) -> usize {
        self.maximum_radical_length
            .unwrap_or_else(|| method.maximum())
    }
    fn wildcard_symbols(self, method: InputMethod) -> TableWildcards {
        self.wildcards.unwrap_or_else(|| {
            if method == InputMethod::Cangjie {
                TableWildcards::cangjie()
            } else {
                TableWildcards::default()
            }
        })
    }
    fn space_commits_first(self, method: InputMethod) -> bool {
        self.space_commits_first_on_single_page
            .unwrap_or(method == InputMethod::Cangjie)
    }
    fn normalized(mut self, method: InputMethod) -> Self {
        if self.realtime {
            self.clear_on_error = false;
        }
        if method != InputMethod::Cangjie {
            self.prefix = false;
        }
        self
    }
}

/// Platform-independent input choices. Frontends supply their own defaults.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct BehaviorOptions {
    /// Unshifted letters compose Chinese regardless of Caps Lock or text case.
    /// English mode and explicit Shift literals retain the delivered text.
    pub ignore_caps_lock_in_chinese: bool,
    /// An actual keypad character finishes visible composition, then emits text.
    /// When disabled, keypad characters follow ordinary IME input handling.
    pub literal_keypad: bool,
}
impl Default for BehaviorOptions {
    fn default() -> Self {
        Self {
            ignore_caps_lock_in_chinese: false,
            literal_keypad: true,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct SessionConfig {
    pub method: InputMethod,
    pub profile: BehaviorProfile,
    pub layout: BopomofoLayout,
    pub behaviors: BehaviorOptions,
    pub smart: SmartOptions,
    /// Start Smart Mandarin by composing an internal sample before returning the session.
    pub prime_smart_mandarin: bool,
    /// Optional native weights. macOS alone opts in; absent means no model I/O.
    #[cfg(feature = "context-model-experiment")]
    pub context_model: Option<String>,
    pub learning: LearningOptions,
    pub user_database: Option<String>,
    pub traditional_selection_keys: Option<String>,
    pub table_selection_keys: Option<String>,
    pub cangjie: Option<TableOptions>,
    pub simplex: Option<TableOptions>,
}
impl Default for SessionConfig {
    fn default() -> Self {
        Self {
            method: InputMethod::Traditional,
            profile: BehaviorProfile::Desktop,
            layout: BopomofoLayout::Standard,
            behaviors: BehaviorOptions::default(),
            smart: SmartOptions::default(),
            prime_smart_mandarin: false,
            #[cfg(feature = "context-model-experiment")]
            context_model: None,
            learning: LearningOptions::default(),
            user_database: None,
            traditional_selection_keys: None,
            table_selection_keys: None,
            cangjie: None,
            simplex: None,
        }
    }
}
impl SessionConfig {
    fn validate(&self) -> Result<(), EngineError> {
        self.smart.validate()?;
        #[cfg(feature = "context-model-experiment")]
        if self.context_model.is_some() && self.method != InputMethod::Smart {
            return Err(EngineError::InvalidInput(
                "Context model requires Smart Mandarin".into(),
            ));
        }
        for options in [self.cangjie, self.simplex].into_iter().flatten() {
            options.validate()?;
        }
        for keys in [&self.traditional_selection_keys, &self.table_selection_keys]
            .into_iter()
            .flatten()
        {
            let bytes = keys.as_bytes();
            if bytes.is_empty()
                || bytes.len() > 32
                || !bytes.iter().all(|b| (0x21..=0x7e).contains(b))
            {
                return Err(EngineError::InvalidInput(
                    "selection keys must contain 1..32 printable ASCII keys".into(),
                ));
            }
            let mut unique = std::collections::HashSet::new();
            if !bytes.iter().all(|key| unique.insert(key)) {
                return Err(EngineError::InvalidInput(
                    "selection keys must be unique".into(),
                ));
            }
        }
        Ok(())
    }
    fn options(&self, method: InputMethod) -> TableOptions {
        let value = match method {
            InputMethod::Cangjie => self.cangjie.unwrap_or_else(|| {
                if self.profile == BehaviorProfile::Touch {
                    TableOptions {
                        realtime: true,
                        prefix: true,
                        ..TableOptions::default()
                    }
                } else {
                    TableOptions::default()
                }
            }),
            InputMethod::Simplex => self.simplex.unwrap_or_else(TableOptions::simplex),
            InputMethod::Traditional | InputMethod::Smart => TableOptions::default(),
        };
        value.normalized(method)
    }
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Modifiers {
    pub shift: bool,
    pub control: bool,
    pub alt: bool,
    pub command: bool,
    pub caps_lock: bool,
    /// Global lock state; it must never classify a main-keyboard key as keypad.
    pub num_lock: bool,
    /// Actual numeric-keypad origin, independent of the global Num Lock state.
    /// Send Num Lock-off navigation/editing as Key operations instead.
    pub keypad: bool,
    pub repeat: bool,
    pub release: bool,
}
#[derive(Clone, Copy, Debug, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Key {
    #[serde(alias = "enter")]
    Return,
    Space,
    Backspace,
    Escape,
    Delete,
    Tab,
    Left,
    Right,
    Up,
    Down,
    Home,
    End,
    PageUp,
    PageDown,
}
#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
pub enum InputOperation {
    Character {
        text: String,
        #[serde(default)]
        modifiers: Modifiers,
    },
    /// An opted-in phonetic key from a touch keyboard.
    TouchPhonetic {
        text: String,
    },
    /// Use provisional cells and targeted one-character candidates for touch phonetics.
    SetTouchPhoneticGrid {
        enabled: bool,
    },
    DirectText {
        text: String,
    },
    Key {
        key: Key,
        #[serde(default)]
        modifiers: Modifiers,
    },
    Select {
        index: usize,
    },
    Page {
        delta: i32,
    },
    MoveHighlight {
        delta: i32,
    },
    SetMethod {
        method: InputMethod,
    },
    SetLayout {
        layout: BopomofoLayout,
    },
    SetProfile {
        profile: BehaviorProfile,
    },
    SetTableOptions {
        method: InputMethod,
        options: TableOptions,
    },
    SetBehaviors {
        behaviors: BehaviorOptions,
    },
    SetSmartOptions {
        options: SmartOptions,
    },
    OpenCandidates {
        index: usize,
    },
    CloseCandidates,
    SetLearningOptions {
        options: LearningOptions,
    },
    AddUserPhrase {
        qstring: String,
        text: String,
    },
    UpdateUserPhrase {
        qstring: String,
        text: String,
        new_qstring: String,
        new_text: String,
    },
    RemoveUserPhrase {
        qstring: String,
        text: String,
    },
    /// Replace a frontend-owned phrase publication, preserving all learning.
    ReplaceUserPhrases {
        phrases: Vec<Unigram>,
    },
    ResetLearning,
    ResetMethodLearning {
        method: InputMethod,
    },
    SaveLearning,
    ImportLegacyUserData {
        path: String,
        #[serde(default)]
        method: Option<InputMethod>,
    },
    ImportUserData {
        archive: UserArchive,
    },
    SetCursor {
        index: usize,
    },
    SetEnglish {
        enabled: bool,
    },
    /// Semantic output-width choice. Gesture recognition belongs to the FE.
    SetFullWidth {
        enabled: bool,
    },
    ToggleFullWidth,
    /// A native Shift-tap recognizer or mode control sends this once per gesture.
    ToggleEnglish,
    /// Explicit frontend handoff policy, independent of native platform names.
    /// Unlike a candidate selection this never records a user preference.
    FinishComposition {
        #[serde(default)]
        complete_reading: bool,
        #[serde(default)]
        select_highlighted_candidate: bool,
        #[serde(default)]
        discard_table_code: bool,
    },
    Finish,
    Reset,
}
impl InputOperation {
    pub fn character(value: char) -> Self {
        Self::Character {
            text: value.to_string(),
            modifiers: Modifiers::default(),
        }
    }
    pub fn key(key: Key) -> Self {
        Self::Key {
            key,
            modifiers: Modifiers::default(),
        }
    }
    fn validate(&self) -> Result<(), EngineError> {
        if let Self::Character { text, .. } | Self::TouchPhonetic { text } = self {
            if text.chars().count() != 1 || text.chars().any(char::is_control) {
                return Err(EngineError::InvalidInput(
                    "character text must be one non-control Unicode scalar".into(),
                ));
            }
        }
        if let Self::DirectText { text } = self {
            if text.is_empty() || text.contains('\0') {
                return Err(EngineError::InvalidInput(
                    "direct text must be nonempty without NUL".into(),
                ));
            }
        }
        if let Self::SetTableOptions { options, .. } = self {
            options.validate()?;
        }
        if matches!(
            self,
            Self::SetTableOptions {
                method: InputMethod::Traditional | InputMethod::Smart,
                ..
            }
        ) {
            return Err(EngineError::InvalidInput(
                "table options require Cangjie or Simplex".into(),
            ));
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
pub struct PhraseFeedback {
    pub text: String,
    pub added: bool,
}

#[derive(Clone, Debug, Default, Eq, PartialEq, Serialize)]
pub struct Effects {
    pub commit: String,
    pub handled: bool,
    pub beep: bool,
    pub delete_backward: bool,
    pub send_return: bool,
    pub discard_composition: bool,
    pub phrase_feedback: Option<PhraseFeedback>,
}
#[derive(Clone, Debug, Default, Eq, PartialEq, Serialize)]
pub struct UserDataSummary {
    pub generation: i64,
    pub revision: i64,
    pub phrases: usize,
    pub overrides: usize,
    pub bigrams: usize,
    pub table_entries: usize,
}
impl From<&UserSnapshot> for UserDataSummary {
    fn from(data: &UserSnapshot) -> Self {
        Self {
            generation: data.generation,
            revision: data.revision,
            phrases: data.phrases.len(),
            overrides: data.overrides.len(),
            bigrams: data.bigrams.len(),
            table_entries: data.table.len(),
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct SessionSnapshot {
    pub schema_version: u32,
    pub kind: &'static str,
    pub method: InputMethod,
    pub profile: BehaviorProfile,
    pub layout: BopomofoLayout,
    pub english: bool,
    pub full_width: bool,
    pub behaviors: BehaviorOptions,
    pub composition: String,
    pub visible_text: String,
    pub smart_options: SmartOptions,
    pub learning: LearningOptions,
    pub user_data: UserDataSummary,
    pub readings: Vec<String>,
    pub reading_cursor: usize,
    pub segments: Vec<SmartSegment>,
    pub candidate_spans: Vec<SmartCandidate>,
    pub marked_phrase: Option<MarkedPhrase>,
    pub reading: String,
    pub phonetic: String,
    pub code: String,
    pub cursor: usize,
    pub cursor_unit: &'static str,
    pub candidates: Vec<String>,
    pub phonetic_suggestions: bool,
    pub phonetic_pending: bool,
    pub phonetic_space_first_tone: bool,
    /// Provisional cells following the completed segments. Never host text.
    pub phonetic_grid: Vec<String>,
    /// Original per-cell display readings, including an unfinished trailing cell.
    /// Model-inferred tones are never substituted for untoned source keys.
    pub local_readings: Vec<String>,
    /// Selected cell index across completed and provisional cells.
    pub phonetic_grid_candidate_target: Option<usize>,
    pub displayed_candidates: Vec<String>,
    pub page: usize,
    pub page_size: usize,
    pub page_count: usize,
    pub highlight: Option<usize>,
    pub table_options: TableOptions,
    pub effects: Effects,
}
#[derive(Debug)]
pub enum EngineError {
    InvalidInput(String),
    Database(DatabaseError),
}
impl fmt::Display for EngineError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(message) => write!(f, "{message}"),
            Self::Database(error) => error.fmt(f),
        }
    }
}
impl std::error::Error for EngineError {}
impl From<DatabaseError> for EngineError {
    fn from(error: DatabaseError) -> Self {
        Self::Database(error)
    }
}

const MAX_TOUCH_PHONETIC_KEYS: usize = 64;
// Six Pinyin letters plus an optional explicit tone key.
const MAX_PINYIN_GRID_KEYS_PER_SYLLABLE: usize = 7;

#[derive(Clone, Debug, Default)]
struct TouchPhonetic {
    raw: String,
    suggestions: Vec<PhoneticSuggestion>,
    grid: TouchPhoneticGrid,
}

#[derive(Clone, Debug, Default)]
struct TouchPhoneticGrid {
    enabled: bool,
    locks: Vec<PhoneticSyllable>,
    // Keep the other displayed cells stable until the next phonetic edit.
    retained_preview: Option<PhoneticSuggestion>,
    target: Option<usize>,
    candidates: Vec<PhoneticChoice>,
}

#[derive(Clone, Debug)]
struct State {
    user_data: UserSnapshot,
    reload_user_data: bool,
    pending_user_changes: Vec<UserChange>,
    table_exact: HashSet<String>,
    smart: SmartState,
    touch_phonetic: TouchPhonetic,
    reading: BopomofoReading,
    code: String,
    candidates: Vec<String>,
    preview: Option<String>,
    final_candidates: bool,
    page: usize,
    highlight: usize,
    page_size: usize,
    display: String,
    english: bool,
    full_width: bool,
}
/// The candidate and phrase-mark target currently presented to a frontend.
#[derive(Debug, PartialEq)]
struct CandidateView {
    candidates: Vec<String>,
    smart_candidates: Vec<SmartCandidate>,
    phonetic_suggestions: Vec<PhoneticSuggestion>,
    phonetic_grid_target: Option<usize>,
    phonetic_grid_candidates: Vec<PhoneticChoice>,
    page: usize,
    highlight: usize,
    page_size: usize,
    marked_phrase: Option<MarkedPhrase>,
}
impl CandidateView {
    fn capture(state: &State) -> Self {
        Self {
            candidates: state.candidates.clone(),
            smart_candidates: state.smart.candidates().to_vec(),
            phonetic_suggestions: state.touch_phonetic.suggestions.clone(),
            phonetic_grid_target: state.touch_phonetic.grid.target,
            phonetic_grid_candidates: state.touch_phonetic.grid.candidates.clone(),
            page: state.page,
            highlight: state.highlight,
            page_size: state.page_size,
            marked_phrase: state.smart.marked_phrase(),
        }
    }
}

/// One isolated input context. The C ABI serializes access with its own mutex.
pub struct InputSession {
    database: ModelDatabase,
    users: UserStore,
    config: SessionConfig,
    candidate_filter: CandidateFilter,
    state: State,
}
impl InputSession {
    pub fn open(path: impl AsRef<Path>, config: SessionConfig) -> Result<Self, EngineError> {
        Self::open_with_candidate_filter(path, config, CandidateFilter::default())
    }

    /// Open with a frontend-owned eligibility policy fixed for this session.
    pub fn open_with_candidate_filter(
        path: impl AsRef<Path>,
        config: SessionConfig,
        candidate_filter: CandidateFilter,
    ) -> Result<Self, EngineError> {
        config.validate()?;
        let database = ModelDatabase::open(path.as_ref())?;
        let users = if let Some(user_path) = &config.user_database {
            UserStore::open(user_path, path.as_ref())?
        } else {
            UserStore::memory()?
        };
        let user_data = users.snapshot()?;
        let state = State {
            user_data,
            reload_user_data: false,
            pending_user_changes: Vec::new(),
            table_exact: HashSet::new(),
            smart: SmartState::with_candidate_filter(config.layout, candidate_filter.clone()),
            touch_phonetic: TouchPhonetic::default(),
            reading: BopomofoReading::new(config.layout),
            code: String::new(),
            candidates: Vec::new(),
            preview: None,
            final_candidates: false,
            page: 0,
            highlight: 0,
            page_size: 9,
            display: String::new(),
            english: false,
            full_width: false,
        };
        let mut result = Self {
            database,
            users,
            config,
            candidate_filter,
            state,
        };
        #[cfg(feature = "context-model-experiment")]
        if let Some(path) = &result.config.context_model {
            let model = crate::context_model::ContextModel::shared(Path::new(path))
                .map_err(EngineError::InvalidInput)?;
            result.state.smart.install_context_model(model);
        }
        result.state.smart.set_options(&result.config.smart);
        result.state.smart.set_user_data(
            &result.database,
            &result.state.user_data,
            result.config.learning,
        )?;
        if result.config.prime_smart_mandarin && result.config.method == InputMethod::Smart {
            result.state.smart.prime(&result.database);
        }
        result.state.page_size = result.selection_keys()?.len();
        Ok(result)
    }
    pub fn snapshot(&self) -> SessionSnapshot {
        self.make_snapshot(Effects::default())
    }
    /// Apply one operation atomically; model/query failures restore the old state.
    pub fn apply(&mut self, operation: InputOperation) -> Result<SessionSnapshot, EngineError> {
        operation.validate()?;
        let before = self.state.clone();
        let config = self.config.clone();
        let mut effects = Effects {
            handled: true,
            ..Effects::default()
        };
        let result = (|| {
            let invalidated_view = self.sync_user_data()?;
            let prepare_after_publication = self.config.prime_smart_mandarin
                && self.config.method == InputMethod::Smart
                && matches!(&operation, InputOperation::ReplaceUserPhrases { .. })
                && self.empty()
                && self.state.candidates.is_empty();
            if invalidated_view
                && matches!(
                    &operation,
                    InputOperation::Character { .. }
                        | InputOperation::TouchPhonetic { .. }
                        | InputOperation::Key { .. }
                        | InputOperation::Select { .. }
                        | InputOperation::Page { .. }
                        | InputOperation::MoveHighlight { .. }
                )
            {
                // The event refers to the old displayed list. Never reinterpret
                // its index/key as a new candidate or a whole-sentence commit.
                self.clear_candidates();
                self.state.smart.cancel_phrase_mark();
                effects.beep = true;
            } else {
                self.execute(operation, &mut effects)?;
                self.accept_marked_phrase_request(&mut effects)?;
            }
            self.refresh_display()?;
            let prepare = prepare_after_publication && !self.state.pending_user_changes.is_empty();
            self.save_user_changes()?;
            if prepare
                && self
                    .state
                    .smart
                    .set_user_data(&self.database, &self.state.user_data, self.config.learning)
                    .is_ok()
            {
                // Publication may arrive after startup and invalidate the graph.
                // Prepare it again using the committed user snapshot, even when
                // another process changed that snapshot during the transaction.
                self.state.smart.prime(&self.database);
            }
            Ok::<(), EngineError>(())
        })();
        if let Err(error) = result {
            self.state = before;
            self.config = config;
            return Err(error);
        }
        effects.commit = self.render_output(&effects.commit);
        Ok(self.make_snapshot(effects))
    }
    /// A pure owned data read for editors/export; no host effects or input changes.
    pub fn user_data(&self) -> Result<UserSnapshot, EngineError> {
        Ok(self.users.snapshot()?)
    }
    fn sync_user_data(&mut self) -> Result<bool, EngineError> {
        let version = self.users.version()?;
        let old_view = CandidateView::capture(&self.state);
        if self.state.reload_user_data
            || version
                != (
                    self.state.user_data.generation,
                    self.state.user_data.revision,
                )
        {
            let data = self.users.snapshot()?;
            self.state
                .smart
                .set_user_data(&self.database, &data, self.config.learning)?;
            self.state.user_data = data;
            self.state.reload_user_data = false;
            if matches!(
                self.config.method,
                InputMethod::Cangjie | InputMethod::Simplex
            ) && !self.state.candidates.is_empty()
            {
                self.table_query(false, &mut Effects::default())?;
                if self.state.candidates == old_view.candidates {
                    self.state.page = old_view.page;
                    self.state.highlight = old_view.highlight;
                }
            }
            if !old_view.phonetic_suggestions.is_empty() {
                self.update_touch_suggestions()?;
            }
            if let Some(target) = old_view.phonetic_grid_target {
                self.open_touch_grid_candidates(target, &mut Effects::default())?;
            } else if self.config.method == InputMethod::Smart
                && !self.touch_phonetic_pending()
                && !old_view.candidates.is_empty()
                && self.state.smart.candidates().is_empty()
            {
                self.state.smart.open_phonetic_candidates(
                    &self.database,
                    None,
                    &self.config.smart,
                    &mut Effects::default(),
                )?;
            }
            self.refresh_display()?;
            if self.state.candidates == old_view.candidates
                && self.state.smart.candidates() == old_view.smart_candidates
                && self.state.touch_phonetic.suggestions == old_view.phonetic_suggestions
                && self.state.touch_phonetic.grid.target == old_view.phonetic_grid_target
                && self.state.touch_phonetic.grid.candidates == old_view.phonetic_grid_candidates
            {
                self.state.page = old_view.page;
                self.state.highlight = old_view.highlight;
            }
            let new_view = CandidateView::capture(&self.state);
            return Ok(
                (!old_view.candidates.is_empty() || old_view.marked_phrase.is_some())
                    && old_view != new_view,
            );
        }
        Ok(false)
    }
    fn save_user_changes(&mut self) -> Result<(), EngineError> {
        let mut changes = std::mem::take(&mut self.state.pending_user_changes);
        changes.extend(self.state.smart.drain_user_changes());
        if changes.is_empty() {
            return Ok(());
        }
        let management = changes.iter().any(|change| {
            !matches!(
                change,
                UserChange::SetOverride { .. }
                    | UserChange::SetBigram(_)
                    | UserChange::IncrementTable { .. }
            )
        });
        for attempt in 0..2 {
            let generation = self.state.user_data.generation;
            let preview = self.state.user_data.preview(&changes)?;
            // Finish every fallible model query before the user transaction commits.
            self.state
                .smart
                .set_user_data(&self.database, &preview, self.config.learning)?;
            self.state.user_data = preview;
            self.refresh_display()?;
            match self.users.apply(generation, &changes)? {
                SaveOutcome::Applied(data) => {
                    self.state.user_data = data;
                    self.state.reload_user_data = true;
                    return Ok(());
                }
                SaveOutcome::Stale(data) => {
                    self.state.user_data = data;
                    self.state.reload_user_data = true;
                    // Old learning must never undo a reset. Explicit dictionary
                    // edits/imports instead get one bounded retry in the new epoch.
                    if !management {
                        return Ok(());
                    }
                    if attempt == 1 {
                        return Err(DatabaseError::Query(
                            "user data changed during dictionary edit; retry the operation".into(),
                        )
                        .into());
                    }
                }
            }
        }
        unreachable!("bounded user save loop always returns")
    }
    fn method_name(&self) -> &'static str {
        match self.config.method {
            InputMethod::Cangjie => "cangjie",
            InputMethod::Simplex => "simplex",
            InputMethod::Traditional => "traditional",
            InputMethod::Smart => "smart",
        }
    }
    fn table_learning_enabled(&self) -> bool {
        self.config.learning.table_learning
            && matches!(
                self.config.method,
                InputMethod::Cangjie | InputMethod::Simplex
            )
            && self.options().learn_selection
    }
    fn phrase_exists(&self, qstring: &str, text: &str) -> Result<bool, EngineError> {
        Ok(self
            .state
            .user_data
            .phrases
            .iter()
            .any(|row| row.qstring == qstring && row.current == text)
            || self
                .database
                .unigrams(qstring)?
                .iter()
                .any(|row| row.current == text))
    }
    fn new_user_phrase(&self, qstring: String, text: String) -> Result<Unigram, EngineError> {
        let probability = self.database.max_unigram_probability()?;
        let mut unknown = self.database.unigrams("*")?;
        unknown.sort_by(|a, b| b.probability.total_cmp(&a.probability));
        let backoff = unknown.first().map_or(0.0, |row| row.backoff);
        Ok(Unigram {
            qstring,
            current: text,
            probability,
            backoff,
        })
    }
    fn add_user_phrase(&mut self, qstring: String, text: String) -> Result<(), EngineError> {
        validate_user_phrase(&qstring, &text)?;
        if !self.phrase_exists(&qstring, &text)? {
            let row = self.new_user_phrase(qstring, text)?;
            self.state
                .pending_user_changes
                .push(UserChange::UpsertPhrase(row));
            self.clear_candidates();
        }
        Ok(())
    }
    fn accept_marked_phrase_request(&mut self, effects: &mut Effects) -> Result<(), EngineError> {
        let Some(phrase) = self.state.smart.take_marked_phrase_request() else {
            return Ok(());
        };
        // The graph generated these blocks: like Manjusri's addUserUnigram,
        // marks may contain punctuation or a multiscalar DirectText block.
        // The external editor's canonical phonetic validation remains separate.
        let added = !self.phrase_exists(&phrase.qstring, &phrase.text)?;
        if added {
            let row = self.new_user_phrase(phrase.qstring, phrase.text.clone())?;
            self.state
                .pending_user_changes
                .push(UserChange::InsertPhraseIfAbsent(row));
        }
        effects.phrase_feedback = Some(PhraseFeedback {
            text: phrase.text,
            added,
        });
        Ok(())
    }
    fn make_snapshot(&self, effects: Effects) -> SessionSnapshot {
        let first = self.state.page.saturating_mul(self.state.page_size);
        let displayed = self
            .state
            .candidates
            .iter()
            .skip(first)
            .take(self.state.page_size)
            .cloned()
            .collect();
        SessionSnapshot {
            schema_version: 1,
            kind: "session",
            method: self.config.method,
            profile: self.config.profile,
            layout: self.config.layout,
            english: self.state.english,
            full_width: self.state.full_width,
            behaviors: self.config.behaviors,
            composition: if self.config.method == InputMethod::Smart {
                self.state.smart.composition()
            } else {
                self.state.display.clone()
            },
            visible_text: self.state.display.clone(),
            smart_options: self.config.smart.clone(),
            learning: self.config.learning,
            user_data: UserDataSummary::from(&self.state.user_data),
            readings: if self.config.method == InputMethod::Smart {
                self.state.smart.completed_readings().to_vec()
            } else {
                Vec::new()
            },
            reading_cursor: if self.config.method == InputMethod::Smart {
                self.state.smart.reading_cursor()
            } else {
                0
            },
            segments: if self.config.method == InputMethod::Smart {
                self.state.smart.segments()
            } else {
                Vec::new()
            },
            marked_phrase: if self.config.method == InputMethod::Smart {
                self.state.smart.marked_phrase()
            } else {
                None
            },
            candidate_spans: if self.config.method == InputMethod::Smart {
                self.state.smart.candidates().to_vec()
            } else {
                Vec::new()
            },
            reading: if self.touch_phonetic_pending() {
                self.pending_phonetic_text(true)
            } else if self.config.method == InputMethod::Smart {
                self.state.smart.reading()
            } else {
                self.state.display.clone()
            },
            phonetic: if self.touch_phonetic_pending() {
                self.touch_phonetic_display()
            } else if self.config.method == InputMethod::Smart {
                self.state.smart.reading()
            } else {
                self.state.reading.display_text()
            },
            code: if self.config.method == InputMethod::Traditional {
                if self.state.reading.is_empty() {
                    String::new()
                } else {
                    self.state.reading.query_key()
                }
            } else {
                self.state.code.clone()
            },
            cursor: if self.touch_phonetic_pending() {
                if self.desktop_phonetics_enabled() {
                    self.state
                        .smart
                        .cursor_with_reading(&self.pending_phonetic_text(true))
                } else if self.phonetic_grid_enabled() {
                    self.state.display.chars().count()
                } else {
                    self.state
                        .smart
                        .cursor_with_reading(&self.touch_phonetic_display())
                }
            } else if self.config.method == InputMethod::Smart {
                self.state.smart.cursor()
            } else {
                self.state.display.chars().count()
            },
            cursor_unit: "unicode_scalar",
            candidates: self.state.candidates.clone(),
            phonetic_suggestions: !self.phonetic_grid_enabled()
                && !self.state.touch_phonetic.suggestions.is_empty(),
            phonetic_pending: self.touch_phonetic_pending(),
            phonetic_space_first_tone: if self.uses_touch_space_insertion() {
                self.pending_space_is_first_tone().unwrap_or(false)
            } else {
                self.touch_first_tone_query().is_some()
            },
            phonetic_grid: self
                .touch_grid_syllables()
                .into_iter()
                .map(|syllable| syllable.text)
                .collect(),
            local_readings: self.local_readings(),
            phonetic_grid_candidate_target: self.state.touch_phonetic.grid.target,
            displayed_candidates: displayed,
            page: self.state.page,
            page_size: self.state.page_size,
            page_count: self.page_count(),
            highlight: if self.state.candidates.is_empty() {
                None
            } else {
                Some(self.state.highlight)
            },
            table_options: self.options(),
            effects,
        }
    }
    fn options(&self) -> TableOptions {
        self.config.options(self.config.method)
    }
    fn page_count(&self) -> usize {
        self.state.candidates.len().div_ceil(self.state.page_size)
    }
    fn empty(&self) -> bool {
        if self.config.method == InputMethod::Smart {
            return !self.touch_phonetic_pending() && self.state.smart.is_empty();
        }
        self.state.reading.is_empty()
            && self.state.code.is_empty()
            && self.state.candidates.is_empty()
            && self.state.preview.is_none()
    }
    fn clear_candidates(&mut self) {
        self.state.table_exact.clear();
        self.state.smart.cancel_candidates();
        if !self.phonetic_grid_enabled() {
            self.state.touch_phonetic.suggestions.clear();
        }
        self.state.touch_phonetic.grid.target = None;
        self.state.touch_phonetic.grid.candidates.clear();
        self.state.candidates.clear();
        self.state.preview = None;
        self.state.page = 0;
        self.state.highlight = 0;
        self.state.final_candidates = false;
    }
    fn clear_composition(&mut self) {
        self.state.smart.clear();
        self.clear_touch_phonetic();
        self.state.reading.clear();
        self.state.code.clear();
        self.state.display.clear();
    }
    fn render_output(&self, text: &str) -> String {
        if !self.state.full_width {
            return text.to_owned();
        }
        text.chars()
            .map(|ch| match ch {
                ' ' => '\u{3000}',
                '!'..='~' => char::from_u32(ch as u32 + 0xfee0).unwrap_or(ch),
                _ => ch,
            })
            .collect()
    }
    fn commit(&mut self, text: &str, effects: &mut Effects) {
        effects.commit.push_str(&self.render_output(text));
        self.clear_composition();
    }
    fn finish(&mut self, effects: &mut Effects) {
        if self.config.method == InputMethod::Smart {
            if self.touch_phonetic_pending() {
                if self.phonetic_grid_enabled() {
                    self.finish_touch_grid(true, effects);
                    return;
                }
                effects.commit.push_str(&self.touch_phonetic_visible_text());
            } else {
                self.state.smart.finish(effects);
            }
            self.clear_composition();
            return;
        }
        let text = self.state.display.clone();
        self.commit(&text, effects);
    }
    fn selection_keys(&self) -> Result<String, EngineError> {
        if self.config.method == InputMethod::Smart {
            return Ok(self.config.smart.selection_keys(self.config.layout));
        }
        if self.config.method == InputMethod::Traditional {
            return Ok(self
                .config
                .traditional_selection_keys
                .clone()
                .unwrap_or_else(|| {
                    match self.config.layout {
                        BopomofoLayout::Hsu => "asdfzxcv",
                        BopomofoLayout::ETen26 => "asdfjkl;",
                        _ => "123456789",
                    }
                    .to_owned()
                }));
        }
        let mut keys = if let Some(keys) = &self.config.table_selection_keys {
            keys.clone()
        } else {
            self.database
                .lookup_table(self.config.method.table(), "__property_selkey")?
                .first()
                .filter(|value| !value.is_empty())
                .cloned()
                .unwrap_or_else(|| "123456789".into())
        };
        // Property keys are validated just like caller supplied keys.
        if keys.len() > 32 || !keys.is_ascii() || keys.chars().any(char::is_control) {
            return Err(EngineError::InvalidInput(
                "invalid dictionary selection keys".into(),
            ));
        }
        if self.options().space_as_first_selection_key && !keys.starts_with(' ') {
            keys.insert(0, ' ');
        }
        Ok(keys)
    }
    fn refresh_display(&mut self) -> Result<(), EngineError> {
        if self.config.method == InputMethod::Smart {
            self.state.display = if self.touch_phonetic_pending() {
                self.touch_phonetic_visible_text()
            } else {
                self.state.smart.visible_text()
            };
            let values: Vec<String> = if !self.state.touch_phonetic.grid.candidates.is_empty() {
                self.state
                    .touch_phonetic
                    .grid
                    .candidates
                    .iter()
                    .map(|choice| choice.text.clone())
                    .collect()
            } else if self.touch_phonetic_pending() && !self.phonetic_grid_enabled() {
                self.state
                    .touch_phonetic
                    .suggestions
                    .iter()
                    .map(|c| c.text.clone())
                    .collect()
            } else {
                self.state
                    .smart
                    .candidates()
                    .iter()
                    .map(|c| c.text.clone())
                    .collect()
            };
            if values != self.state.candidates {
                self.state.page = 0;
                self.state.highlight = 0;
            }
            self.state.candidates = values;
            self.state.page_size = self.selection_keys()?.len();
            return Ok(());
        }
        self.state.display = if let Some(preview) = &self.state.preview {
            preview.clone()
        } else if self.config.method == InputMethod::Traditional {
            self.state.reading.display_text()
        } else {
            let mut result = String::new();
            for key in self.state.code.chars() {
                let values = self.database.lookup_table(
                    self.config.method.table(),
                    &format!("__property_keyname-{key}"),
                )?;
                result.push_str(values.first().map(String::as_str).unwrap_or_else(|| ""));
                if values.is_empty() {
                    result.push(key);
                }
            }
            result
        };
        Ok(())
    }
    fn select_absolute(&mut self, index: usize, effects: &mut Effects) -> Result<(), EngineError> {
        if self.state.touch_phonetic.grid.target.is_some() {
            return self.select_touch_grid_candidate(index);
        }
        if !self.phonetic_grid_enabled() && !self.state.touch_phonetic.suggestions.is_empty() {
            return self.select_touch_suggestion(index, true, effects);
        }
        if self.config.method == InputMethod::Smart {
            self.state.smart.select_phonetic_candidate(
                &self.database,
                index,
                &self.config.smart,
            )?;
            self.clear_candidates();
            return Ok(());
        }
        let selected = self.state.candidates.get(index).cloned().ok_or_else(|| {
            EngineError::InvalidInput("candidate index is outside the list".into())
        })?;
        if self.table_learning_enabled() && index != 0 && self.state.table_exact.contains(&selected)
        {
            self.state
                .pending_user_changes
                .push(UserChange::IncrementTable {
                    method: self.method_name().to_owned(),
                    code: self.state.code.clone(),
                    current: selected.clone(),
                });
        }
        self.commit(&selected, effects);
        Ok(())
    }
    fn commit_highlighted_without_learning(
        &mut self,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let text = self
            .state
            .candidates
            .get(self.selected_index())
            .cloned()
            .ok_or_else(|| {
                EngineError::InvalidInput("candidate index is outside the list".into())
            })?;
        self.commit(&text, effects);
        Ok(())
    }
    fn selected_index(&self) -> usize {
        self.state.page * self.state.page_size + self.state.highlight
    }
    fn page(&mut self, delta: i32, effects: &mut Effects) {
        let count = self.page_count();
        if count == 0 {
            return;
        }
        self.state.page =
            (self.state.page as i64 + i64::from(delta)).rem_euclid(count as i64) as usize;
        self.state.highlight = 0;
        effects.beep |= count == 1 && delta != 0;
    }
    fn move_highlight(&mut self, delta: i32, effects: &mut Effects) {
        let count = self.state.candidates.len();
        if count == 0 {
            return;
        }
        let requested = self.selected_index() as i64 + i64::from(delta);
        // A single page cannot flip to another page at its boundary.
        let next = if self.page_count() == 1 {
            effects.beep |= requested < 0 || requested >= count as i64;
            requested.clamp(0, count as i64 - 1) as usize
        } else {
            requested.rem_euclid(count as i64) as usize
        };
        self.state.page = next / self.state.page_size;
        self.state.highlight = next % self.state.page_size;
    }
    fn execute(
        &mut self,
        operation: InputOperation,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        match operation {
            InputOperation::Character { text, modifiers } => {
                self.character(text.chars().next().unwrap(), modifiers, effects)?
            }
            InputOperation::TouchPhonetic { text } => {
                self.touch_phonetic(text.chars().next().unwrap(), effects)?;
            }
            InputOperation::SetTouchPhoneticGrid { enabled } => {
                if enabled != self.state.touch_phonetic.grid.enabled {
                    self.clear_candidates();
                    self.state.touch_phonetic.grid.enabled = enabled;
                    self.state.touch_phonetic.grid.locks.clear();
                    self.state.touch_phonetic.grid.retained_preview = None;
                    self.update_touch_phonetic(effects)?;
                }
            }
            InputOperation::DirectText { text } => self.direct_text(&text, effects)?,
            InputOperation::Key { key, modifiers } => self.key(key, modifiers, effects)?,
            InputOperation::Select { index } => {
                if index >= self.state.page_size {
                    return Err(EngineError::InvalidInput(
                        "candidate index is not page-local".into(),
                    ));
                }
                self.select_absolute(self.state.page * self.state.page_size + index, effects)?;
            }
            InputOperation::Page { delta } => self.page(delta, effects),
            InputOperation::MoveHighlight { delta } => self.move_highlight(delta, effects),
            InputOperation::SetMethod { method } => {
                if method != self.config.method {
                    self.finish(effects);
                    self.config.method = method;
                    self.state.page_size = self.selection_keys()?.len();
                }
            }
            InputOperation::SetProfile { profile } => {
                if profile != self.config.profile {
                    if self.touch_phonetic_pending() {
                        self.accept_touch_grid_prefix(effects)?;
                        self.clear_touch_phonetic();
                    } else if self.state.touch_phonetic.grid.target.is_some() {
                        self.clear_candidates();
                    }
                }
                self.config.profile = profile;
            }
            InputOperation::SetLayout { layout } => {
                if layout != self.config.layout {
                    self.finish(effects);
                    self.config.layout = layout;
                    self.state.reading = BopomofoReading::new(layout);
                    self.state.smart.set_layout(layout);
                    self.state.page_size = self.selection_keys()?.len();
                }
            }
            InputOperation::SetTableOptions { method, options } => {
                if method == self.config.method {
                    self.finish(effects);
                }
                match method {
                    InputMethod::Cangjie => self.config.cangjie = Some(options.normalized(method)),
                    InputMethod::Simplex => self.config.simplex = Some(options.normalized(method)),
                    InputMethod::Traditional | InputMethod::Smart => unreachable!(),
                }
            }
            InputOperation::SetBehaviors { behaviors } => self.config.behaviors = behaviors,
            InputOperation::SetSmartOptions { options } => {
                options.validate()?;
                if self.desktop_phonetics_enabled()
                    && !options.omit_tone
                    && self.touch_phonetic_pending()
                {
                    self.finish(effects);
                }
                self.state.smart.set_options(&options);
                self.config.smart = options;
                if self.config.method == InputMethod::Smart {
                    self.clear_candidates();
                    if self.phonetic_grid_enabled() && self.touch_phonetic_pending() {
                        self.update_touch_phonetic(effects)?;
                    }
                }
            }
            InputOperation::OpenCandidates { index } => {
                if self.config.method != InputMethod::Smart {
                    return Err(EngineError::InvalidInput(
                        "open_candidates requires Smart Mandarin".into(),
                    ));
                }
                if self.desktop_phonetics_enabled() {
                    if !self.resolve_desktop_phonetics(effects)? {
                        return Ok(());
                    }
                } else if self.phonetic_grid_enabled() {
                    return self.open_touch_grid_candidates(index, effects);
                }
                if index >= self.state.smart.completed_readings().len() {
                    return Err(EngineError::InvalidInput(
                        "candidate target is outside completed readings".into(),
                    ));
                }
                if self.touch_phonetic_pending() {
                    effects.beep = true;
                } else {
                    self.clear_candidates();
                    self.state.smart.open_phonetic_candidates(
                        &self.database,
                        Some(index),
                        &self.config.smart,
                        effects,
                    )?;
                }
            }
            InputOperation::CloseCandidates => {
                if self.config.method != InputMethod::Smart {
                    return Err(EngineError::InvalidInput(
                        "close_candidates requires Smart Mandarin".into(),
                    ));
                }
                self.clear_candidates();
            }
            InputOperation::SetLearningOptions { options } => {
                self.state
                    .smart
                    .set_user_data(&self.database, &self.state.user_data, options)?;
                self.config.learning = options;
                self.clear_candidates();
            }
            InputOperation::AddUserPhrase { qstring, text } => {
                self.add_user_phrase(qstring, text)?
            }
            InputOperation::UpdateUserPhrase {
                qstring,
                text,
                new_qstring,
                new_text,
            } => {
                if !self
                    .state
                    .user_data
                    .phrases
                    .iter()
                    .any(|row| row.qstring == qstring && row.current == text)
                {
                    return Err(EngineError::InvalidInput(
                        "user phrase does not exist".into(),
                    ));
                }
                validate_user_phrase(&new_qstring, &new_text)?;
                if (qstring != new_qstring || text != new_text)
                    && self.phrase_exists(&new_qstring, &new_text)?
                {
                    return Err(EngineError::InvalidInput(
                        "replacement phrase already exists".into(),
                    ));
                }
                if qstring != new_qstring || text != new_text {
                    let row = self.new_user_phrase(new_qstring, new_text)?;
                    self.state
                        .pending_user_changes
                        .push(UserChange::RemovePhrase {
                            qstring,
                            current: text,
                        });
                    self.state
                        .pending_user_changes
                        .push(UserChange::UpsertPhrase(row));
                    self.clear_candidates();
                }
            }
            InputOperation::RemoveUserPhrase { qstring, text } => {
                if qstring.is_empty()
                    || text.is_empty()
                    || qstring.contains('\0')
                    || text.contains('\0')
                {
                    return Err(EngineError::InvalidInput(
                        "phrase query and text must be nonempty without NUL".into(),
                    ));
                }
                self.state
                    .pending_user_changes
                    .push(UserChange::RemovePhrase {
                        qstring,
                        current: text,
                    });
                self.clear_candidates();
            }
            InputOperation::ReplaceUserPhrases { phrases } => {
                UserSnapshot {
                    phrases: phrases.clone(),
                    ..UserSnapshot::default()
                }
                .validate()?;
                if phrases != self.state.user_data.phrases {
                    for row in &self.state.user_data.phrases {
                        self.state
                            .pending_user_changes
                            .push(UserChange::RemovePhrase {
                                qstring: row.qstring.clone(),
                                current: row.current.clone(),
                            });
                    }
                    self.state
                        .pending_user_changes
                        .extend(phrases.into_iter().map(UserChange::UpsertPhrase));
                    self.clear_candidates();
                }
            }
            InputOperation::ResetLearning => {
                self.state
                    .pending_user_changes
                    .push(UserChange::ResetLearning);
                self.clear_candidates();
            }
            InputOperation::ResetMethodLearning { method } => {
                let change = match method {
                    InputMethod::Smart => UserChange::ResetSmartLearning,
                    InputMethod::Cangjie => UserChange::ResetTableLearning {
                        method: "cangjie".into(),
                    },
                    InputMethod::Simplex => UserChange::ResetTableLearning {
                        method: "simplex".into(),
                    },
                    InputMethod::Traditional => {
                        return Err(EngineError::InvalidInput(
                            "Traditional Bopomofo has no learned data".into(),
                        ))
                    }
                };
                self.state.pending_user_changes.push(change);
                if method == self.config.method {
                    self.clear_candidates();
                }
            }
            InputOperation::SaveLearning => {}
            InputOperation::ImportLegacyUserData { path, method } => {
                let method = match method {
                    None => None,
                    Some(InputMethod::Cangjie) => Some("cangjie"),
                    Some(InputMethod::Simplex) => Some("simplex"),
                    _ => {
                        return Err(EngineError::InvalidInput(
                            "legacy table import requires Cangjie or Simplex".into(),
                        ))
                    }
                };
                let changes = self.users.read_legacy(path, method)?;
                self.state.pending_user_changes.extend(changes);
                self.clear_candidates();
            }
            InputOperation::ImportUserData { archive } => {
                self.state.pending_user_changes.extend(archive.changes()?);
                self.clear_candidates();
            }
            InputOperation::SetCursor { index } => {
                if self.config.method != InputMethod::Smart
                    || self.touch_phonetic_pending()
                    || !self.state.smart.set_cursor(index)
                {
                    return Err(EngineError::InvalidInput(
                        "cursor is outside the completed reading range".into(),
                    ));
                }
                self.clear_candidates();
            }
            InputOperation::SetEnglish { enabled } => {
                if enabled != self.state.english {
                    self.finish(effects);
                    self.state.english = enabled;
                }
            }
            InputOperation::SetFullWidth { enabled } => self.state.full_width = enabled,
            InputOperation::ToggleFullWidth => self.state.full_width = !self.state.full_width,
            InputOperation::ToggleEnglish => {
                self.finish(effects);
                self.state.english = !self.state.english;
            }
            InputOperation::FinishComposition {
                complete_reading,
                select_highlighted_candidate,
                discard_table_code,
            } => {
                if self.config.method == InputMethod::Smart {
                    if self.touch_phonetic_pending() {
                        if self.phonetic_grid_enabled() {
                            self.finish_touch_grid(complete_reading, effects);
                            return Ok(());
                        }
                        if !complete_reading {
                            self.clear_touch_phonetic();
                        } else if self
                            .state
                            .touch_phonetic
                            .suggestions
                            .get(self.selected_index())
                            .is_some_and(|c| c.consumed == self.state.touch_phonetic.raw.len())
                        {
                            self.select_touch_suggestion(self.selected_index(), false, effects)?;
                        }
                    }
                    if complete_reading {
                        self.state.smart.complete_reading_for_handoff(
                            &self.database,
                            &self.config.smart,
                            effects,
                        )?;
                    }
                    self.finish(effects);
                } else if matches!(
                    self.config.method,
                    InputMethod::Cangjie | InputMethod::Simplex
                ) && discard_table_code
                {
                    self.clear_composition();
                } else if select_highlighted_candidate && !self.state.candidates.is_empty() {
                    self.commit_highlighted_without_learning(effects)?;
                } else {
                    self.finish(effects);
                }
            }
            InputOperation::Finish => self.finish(effects),
            InputOperation::Reset => self.clear_composition(),
        }
        Ok(())
    }
    fn touch_phonetic_pending(&self) -> bool {
        !self.state.touch_phonetic.raw.is_empty()
    }

    fn touch_phonetic_display(&self) -> String {
        phonetic_display(self.config.layout, &self.state.touch_phonetic.raw)
    }

    fn pending_phonetic_text(&self, include_unmatched: bool) -> String {
        if !self.desktop_phonetics_enabled() {
            return self.touch_phonetic_display();
        }
        let preview = self.touch_grid_preview();
        let mut text = preview.map_or_else(String::new, |choice| choice.text.clone());
        if include_unmatched {
            let matched = preview.map_or(0, |choice| choice.consumed);
            text.push_str(&phonetic_display(
                self.config.layout,
                &self.state.touch_phonetic.raw[matched..],
            ));
        }
        text
    }

    fn touch_phonetic_visible_text(&self) -> String {
        let reading = self.pending_phonetic_text(true);
        if self.phonetic_grid_enabled() && !self.desktop_phonetics_enabled() {
            self.state.smart.composition() + &reading
        } else {
            self.state.smart.visible_text_with_reading(&reading)
        }
    }

    fn clear_touch_phonetic(&mut self) {
        self.state.touch_phonetic.raw.clear();
        self.state.touch_phonetic.suggestions.clear();
        self.state.touch_phonetic.grid.locks.clear();
        self.state.touch_phonetic.grid.retained_preview = None;
        self.clear_candidates();
    }

    fn touch_first_tone_query(&self) -> Option<String> {
        if !self.touch_phonetic_pending() || !self.state.touch_phonetic.grid.locks.is_empty() {
            return None;
        }
        exact_toned_syllable(
            self.config.layout,
            &format!("{} ", self.state.touch_phonetic.raw),
        )
    }

    fn desktop_phonetics_enabled(&self) -> bool {
        self.config.profile == BehaviorProfile::Desktop
            && self.config.method == InputMethod::Smart
            && self.config.smart.omit_tone
            && !self.state.english
    }

    fn phonetic_grid_enabled(&self) -> bool {
        self.config.method == InputMethod::Smart
            && !self.state.english
            && (self.desktop_phonetics_enabled()
                || (self.config.profile == BehaviorProfile::Touch
                    && self.state.touch_phonetic.grid.enabled))
    }

    fn touch_grid_limit(&self) -> usize {
        self.config
            .smart
            .max_completed_syllables
            .saturating_sub(usize::from(self.config.smart.shift_at_limit))
    }

    fn touch_grid_preview(&self) -> Option<&PhoneticSuggestion> {
        if !self.phonetic_grid_enabled() {
            return None;
        }
        let pending = &self.state.touch_phonetic;
        pending
            .grid
            .retained_preview
            .as_ref()
            .or_else(|| pending.suggestions.first())
    }

    fn touch_grid_syllables(&self) -> Vec<PhoneticSyllable> {
        let mut cells = self
            .touch_grid_preview()
            .map_or_else(Vec::new, PhoneticSuggestion::syllables);
        cells.truncate(
            self.touch_grid_limit()
                .saturating_sub(self.state.smart.completed_readings().len()),
        );
        cells
    }

    fn local_readings(&self) -> Vec<String> {
        if self.config.method != InputMethod::Smart
            || self.config.profile != BehaviorProfile::Touch
            || self.state.english
        {
            return Vec::new();
        }
        let mut readings: Vec<String> = self
            .state
            .smart
            .completed_readings()
            .iter()
            .enumerate()
            .map(|(index, query)| {
                if let Some(Some(raw)) = self.state.smart.reading_sources().get(index) {
                    phonetic_display(self.config.layout, raw.trim_end_matches(' '))
                } else if query.len() == 2 {
                    crate::reading_codec::decode_reading(query, &Default::default())
                        .map_or_else(|_| String::new(), |decoded| decoded.reading)
                } else {
                    String::new()
                }
            })
            .collect();
        if self.phonetic_grid_enabled() && self.touch_phonetic_pending() {
            let raw = &self.state.touch_phonetic.raw;
            let syllables = self.touch_grid_syllables();
            let consumed = syllables.last().map_or(0, |syllable| syllable.end);
            readings.extend(syllables.iter().map(|syllable| {
                phonetic_display(
                    self.config.layout,
                    raw[syllable.start..syllable.end].trim_end_matches(' '),
                )
            }));
            if consumed < raw.len() {
                readings.push(phonetic_display(self.config.layout, &raw[consumed..]));
            }
        } else if !self.state.smart.reading().is_empty() {
            readings.push(self.state.smart.reading());
        }
        readings
    }

    fn finish_touch_grid(&mut self, include_unmatched: bool, effects: &mut Effects) {
        if self.desktop_phonetics_enabled() {
            effects.commit.push_str(
                &self
                    .state
                    .smart
                    .visible_text_with_reading(&self.pending_phonetic_text(include_unmatched)),
            );
            self.clear_composition();
            return;
        }
        self.state.smart.finish(effects);
        let matched = if let Some(preview) = self.touch_grid_preview() {
            effects.commit.push_str(&preview.text);
            preview.consumed
        } else {
            0
        };
        if include_unmatched {
            effects.commit.push_str(&phonetic_display(
                self.config.layout,
                &self.state.touch_phonetic.raw[matched..],
            ));
        }
        self.clear_composition();
    }

    fn update_touch_suggestions(&mut self) -> Result<(), EngineError> {
        let pending = &self.state.touch_phonetic;
        self.state.touch_phonetic.suggestions = if self.phonetic_grid_enabled() {
            suggestions_with_choices(
                self.config.layout,
                &pending.raw,
                &self.database,
                &self.state.user_data,
                self.config.learning.user_phrases,
                &self.candidate_filter,
                &pending.grid.locks,
            )?
        } else {
            suggestions(
                self.config.layout,
                &pending.raw,
                &self.database,
                &self.state.user_data,
                self.config.learning.user_phrases,
                &self.candidate_filter,
            )?
        };
        Ok(())
    }

    fn update_touch_phonetic(&mut self, effects: &mut Effects) -> Result<(), EngineError> {
        self.update_touch_suggestions()?;
        if !self.phonetic_grid_enabled() {
            return Ok(());
        }
        let limit = self.touch_grid_limit();
        while let Some(best) = self.state.touch_phonetic.suggestions.first() {
            let completed = self.state.smart.completed_readings().len();
            let provisional = best
                .chunks
                .iter()
                .map(|chunk| chunk.syllable_ends.len())
                .sum::<usize>();
            let overflow = (completed + provisional).saturating_sub(limit);
            if overflow == 0 {
                break;
            }
            if self.desktop_phonetics_enabled() && self.state.smart.reading_cursor() < completed {
                return self.accept_touch_grid_prefix(effects);
            }
            let pending = &self.state.touch_phonetic;
            if self.config.layout == BopomofoLayout::HanyuPinyin
                && best.may_merge_pinyin_tail(&pending.raw, overflow, &pending.grid.locks)
            {
                // A legal longer spelling can still make these two cells one.
                break;
            }
            let consumed = self.state.smart.shift_touch_prefix(
                &self.database,
                best.chunks.first(),
                &self.config.smart,
                effects,
            )?;
            if consumed > 0 {
                self.consume_touch_raw_prefix(consumed);
                self.update_touch_suggestions()?;
            } else if self.state.smart.completed_readings().len() >= completed {
                return Err(EngineError::InvalidInput(
                    "touch phonetic prefix could not be shifted".into(),
                ));
            }
        }
        Ok(())
    }

    fn consume_touch_raw_prefix(&mut self, consumed: usize) {
        let pending = &mut self.state.touch_phonetic;
        pending.raw.drain(..consumed);
        pending.grid.retained_preview = None;
        pending.grid.locks.retain_mut(|choice| {
            if choice.start < consumed {
                return false;
            }
            choice.start -= consumed;
            choice.end -= consumed;
            true
        });
    }

    fn open_touch_grid_candidates(
        &mut self,
        index: usize,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let completed = self.state.smart.completed_readings().len();
        self.clear_candidates();
        if index < completed {
            self.state.smart.open_touch_candidates(
                &self.database,
                index,
                &self.config.smart,
                effects,
            )?;
            if !self.state.smart.candidates().is_empty() {
                self.state.touch_phonetic.grid.target = Some(index);
            }
        } else if let Some(syllable) = self.touch_grid_syllables().get(index - completed) {
            let pending = &mut self.state.touch_phonetic;
            pending.grid.candidates = character_choices(
                self.config.layout,
                &pending.raw[syllable.start..syllable.end],
                &self.database,
                &self.state.user_data,
                self.config.learning.user_phrases,
                &self.candidate_filter,
            )?;
            if pending.grid.candidates.is_empty() {
                effects.beep = true;
            } else {
                pending.grid.target = Some(index);
            }
        } else {
            effects.beep = true;
        }
        Ok(())
    }

    fn select_touch_grid_candidate(&mut self, index: usize) -> Result<(), EngineError> {
        let completed = self.state.smart.completed_readings().len();
        let target = self
            .state
            .touch_phonetic
            .grid
            .target
            .expect("open grid target");
        if target < completed {
            self.state.smart.select_phonetic_candidate(
                &self.database,
                index,
                &self.config.smart,
            )?;
            self.clear_candidates();
        } else {
            let mut preview = self
                .touch_grid_preview()
                .cloned()
                .ok_or_else(|| EngineError::InvalidInput("touch grid has no preview".into()))?;
            let cell = target - completed;
            let mut syllables = preview.syllables();
            let selected = syllables.get_mut(cell).ok_or_else(|| {
                EngineError::InvalidInput("touch grid target is outside the preview".into())
            })?;
            let pending = &mut self.state.touch_phonetic;
            let choice = pending.grid.candidates.get(index).ok_or_else(|| {
                EngineError::InvalidInput("candidate index is outside the touch grid list".into())
            })?;
            selected.query.clone_from(&choice.query);
            selected.text.clone_from(&choice.text);
            pending
                .grid
                .locks
                .retain(|lock| lock.end <= selected.start || lock.start >= selected.end);
            pending.grid.locks.push(selected.clone());

            // Only the word containing the corrected character needs to
            // be split. Other dictionary words retain their original spans.
            let mut start = 0;
            for (word, chunk) in preview.chunks.iter().enumerate() {
                let end = start + chunk.syllable_ends.len();
                if cell < end {
                    let replacements = syllables[start..end].iter().map(|syllable| PhoneticChunk {
                        query: syllable.query.clone(),
                        text: syllable.text.clone(),
                        syllable_ends: vec![syllable.end],
                    });
                    preview.chunks.splice(word..=word, replacements);
                    break;
                }
                start = end;
            }
            preview.text = syllables
                .iter()
                .map(|syllable| syllable.text.as_str())
                .collect();
            pending.grid.retained_preview = Some(preview);
            self.clear_candidates();
        }
        Ok(())
    }

    fn accept_touch_grid_prefix(&mut self, effects: &mut Effects) -> Result<(), EngineError> {
        if !self.phonetic_grid_enabled() {
            return Ok(());
        }
        let is_desktop = self.desktop_phonetics_enabled();
        if let Some(preview) = self.state.touch_phonetic.grid.retained_preview.take() {
            let mut smart = self.state.smart.clone();
            let mut materialized = Effects::default();
            match smart.choose_phonetic_words(
                &self.database,
                PhoneticWordInput {
                    chunks: &preview.chunks,
                    raw: Some(self.state.touch_phonetic.raw.as_str()),
                },
                &self.config.smart,
                false,
                !is_desktop,
                &mut materialized,
            ) {
                Ok(()) => {
                    self.state.smart = smart;
                    effects.commit.push_str(&materialized.commit);
                }
                Err(DatabaseError::InvalidData(_)) => {
                    // A neighboring character can belong only to its
                    // original dictionary word. Confirm the displayed prefix.
                    if is_desktop {
                        effects
                            .commit
                            .push_str(&self.state.smart.visible_text_with_reading(&preview.text));
                        self.state.smart.clear();
                    } else {
                        self.state.smart.finish(effects);
                        effects.commit.push_str(&preview.text);
                    }
                }
                Err(error) => return Err(error.into()),
            }
            self.consume_touch_raw_prefix(preview.consumed);
            self.clear_candidates();
            self.update_touch_phonetic(effects)?;
        } else if !self.state.touch_phonetic.suggestions.is_empty() {
            self.select_touch_suggestion(0, false, effects)?;
        }
        Ok(())
    }

    fn touch_phonetic(
        &mut self,
        character: char,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let layout = self.config.layout;
        if self.config.profile != BehaviorProfile::Touch
            || self.config.method != InputMethod::Smart
            || self.state.english
            || !layout.is_reading_key(character)
            || !self.state.smart.touch_reading_keys().is_empty()
            || (!self.touch_phonetic_pending()
                && !self.phonetic_grid_enabled()
                && !self.state.candidates.is_empty())
        {
            return self.character(character, Modifiers::default(), effects);
        }
        self.push_phonetic_key(character, effects)
    }

    fn push_phonetic_key(
        &mut self,
        character: char,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let layout = self.config.layout;
        // Compact layouts reuse their tone keys as initials.
        let is_unambiguous_tone =
            !layout.has_ambiguous_tone_keys() && layout.is_tone_key(character);
        if is_unambiguous_tone && !self.touch_phonetic_pending() {
            if !self.desktop_phonetics_enabled() {
                return self.character(character, Modifiers::default(), effects);
            }
            return self.state.smart.character(
                &self.database,
                character,
                Modifiers::default(),
                &self.config.smart,
                effects,
            );
        }
        let desktop = self.desktop_phonetics_enabled();
        let raw_limit =
            if self.phonetic_grid_enabled() && (desktop || layout == BopomofoLayout::HanyuPinyin) {
                (self.config.smart.max_completed_syllables + usize::from(desktop))
                    * MAX_PINYIN_GRID_KEYS_PER_SYLLABLE
            } else {
                MAX_TOUCH_PHONETIC_KEYS
            };
        if self.state.touch_phonetic.raw.len() >= raw_limit {
            effects.beep = true;
            return Ok(());
        }
        self.clear_candidates();
        let pending = &mut self.state.touch_phonetic;
        let end = pending.raw.len();
        if is_unambiguous_tone {
            if let Some(lock) = pending.grid.locks.iter().find(|lock| lock.end == end) {
                if exact_toned_syllable(layout, &pending.raw[lock.start..]).is_some() {
                    effects.beep = true;
                    return Ok(());
                }
            }
        }
        pending.grid.retained_preview = None;
        pending.raw.push(character.to_ascii_lowercase());
        if is_unambiguous_tone {
            pending.grid.locks.retain_mut(|lock| {
                if lock.end != end {
                    return true;
                }
                if exact_toned_syllable(layout, &pending.raw[lock.start..]).as_deref()
                    != Some(lock.query.as_str())
                {
                    return false;
                }
                lock.end += 1;
                true
            });
            if let Some(query) = exact_toned_syllable(layout, &pending.raw) {
                if !pending.grid.locks.is_empty() {
                    self.update_touch_suggestions()?;
                    return self.select_touch_suggestion(0, false, effects);
                }
                if self.state.smart.complete_touch_reading(
                    &self.database,
                    &query,
                    &self.config.smart,
                    effects,
                )? {
                    self.clear_touch_phonetic();
                    return Ok(());
                }
            }
        }
        self.update_touch_phonetic(effects)
    }

    fn select_touch_suggestion(
        &mut self,
        index: usize,
        learn: bool,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let choice = self
            .state
            .touch_phonetic
            .suggestions
            .get(index)
            .cloned()
            .ok_or_else(|| {
                EngineError::InvalidInput("suggestion index is outside the live list".into())
            })?;
        let append = !self.desktop_phonetics_enabled();
        self.state.smart.choose_phonetic_words(
            &self.database,
            PhoneticWordInput {
                chunks: &choice.chunks,
                raw: (!append || self.phonetic_grid_enabled())
                    .then_some(self.state.touch_phonetic.raw.as_str()),
            },
            &self.config.smart,
            learn,
            append,
            effects,
        )?;
        self.consume_touch_raw_prefix(choice.consumed);
        self.clear_candidates();
        self.update_touch_phonetic(effects)
    }

    fn resolve_desktop_phonetics(&mut self, effects: &mut Effects) -> Result<bool, EngineError> {
        if self.touch_phonetic_pending() {
            self.accept_touch_grid_prefix(effects)?;
        }
        let resolved = !self.touch_phonetic_pending();
        effects.beep |= !resolved;
        Ok(resolved)
    }

    fn complete_desktop_first_tone(&mut self, effects: &mut Effects) -> Result<bool, EngineError> {
        let pending = &self.state.touch_phonetic;
        if self
            .touch_grid_preview()
            .is_none_or(|preview| preview.consumed != pending.raw.len())
        {
            return Ok(false);
        }
        let raw = format!("{} ", pending.raw);
        // Parse the whole pending phrase with a first-tone delimiter on its
        // final syllable. A partial match must not consume the user's Space.
        let Some(choice) = suggestions_with_choices(
            self.config.layout,
            &raw,
            &self.database,
            &self.state.user_data,
            self.config.learning.user_phrases,
            &self.candidate_filter,
            &pending.grid.locks,
        )?
        .into_iter()
        .find(|choice| choice.consumed == raw.len()) else {
            return Ok(false);
        };
        self.state.touch_phonetic.raw = raw;
        self.state.touch_phonetic.grid.retained_preview = Some(choice);
        self.accept_touch_grid_prefix(effects)?;
        Ok(true)
    }

    fn desktop_phonetic_key(
        &mut self,
        key: Key,
        modifiers: Modifiers,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        match key {
            Key::Backspace => self.touch_phonetic_key(key, effects),
            Key::Escape if self.config.smart.clear_composing_with_escape && !modifiers.shift => {
                self.clear_composition();
                effects.discard_composition = true;
                Ok(())
            }
            Key::Escape => self.touch_phonetic_key(key, effects),
            Key::Space if self.touch_first_tone_query().is_some() => {
                self.touch_phonetic_key(key, effects)
            }
            Key::Space if !self.config.smart.space_opens_candidates => {
                // A compact layout may reuse the final tone key as an initial.
                // Honor the full preview's explicit tone before trying a new
                // first-tone delimiter, just as the touch insertion policy does.
                let explicit_final_tone = self.pending_space_is_first_tone() == Some(false);
                if (explicit_final_tone || !self.complete_desktop_first_tone(effects)?)
                    && self.resolve_desktop_phonetics(effects)?
                {
                    self.key(key, modifiers, effects)?;
                }
                Ok(())
            }
            _ => {
                if self.resolve_desktop_phonetics(effects)? {
                    self.key(key, modifiers, effects)?;
                }
                Ok(())
            }
        }
    }

    fn uses_touch_space_insertion(&self) -> bool {
        self.config.profile == BehaviorProfile::Touch
            && self.phonetic_grid_enabled()
            && !self.config.smart.space_opens_candidates
    }

    fn pending_space_is_first_tone(&self) -> Option<bool> {
        let raw = &self.state.touch_phonetic.raw;
        let syllables = self.touch_grid_syllables();
        let last = syllables.last().filter(|last| last.end == raw.len())?;
        let source = &raw[last.start..last.end];
        let completed = syllable_queries(self.config.layout, source).len() == 1
            || self
                .state
                .touch_phonetic
                .grid
                .locks
                .iter()
                .any(|choice| choice.end == raw.len());
        Some(!completed)
    }

    /// Touch Space specifies only the final untoned syllable. A completed tone
    /// or explicit choice is followed by a real, still-editable composing space.
    fn touch_grid_space(&mut self, effects: &mut Effects) -> Result<(), EngineError> {
        match self.pending_space_is_first_tone() {
            None => {
                effects.beep = true;
                Ok(())
            }
            Some(true) => self.push_phonetic_key(' ', effects),
            Some(false) => {
                self.accept_touch_grid_prefix(effects)?;
                self.state
                    .smart
                    .direct_text(&self.database, " ", &self.config.smart, effects)?;
                self.clear_candidates();
                Ok(())
            }
        }
    }

    fn touch_phonetic_key(&mut self, key: Key, effects: &mut Effects) -> Result<(), EngineError> {
        match key {
            Key::Backspace => {
                let pending = &mut self.state.touch_phonetic;
                pending.grid.retained_preview = None;
                pending.raw.pop();
                pending
                    .grid
                    .locks
                    .retain(|choice| choice.end <= pending.raw.len());
                self.clear_candidates();
                self.update_touch_phonetic(effects)?;
                if !self.touch_phonetic_pending() {
                    effects.discard_composition = self.state.smart.is_empty();
                }
            }
            Key::Escape => {
                if self.state.touch_phonetic.grid.target.is_some() {
                    self.clear_candidates();
                } else {
                    self.clear_touch_phonetic();
                    effects.discard_composition = self.state.smart.is_empty();
                }
            }
            Key::Space if self.uses_touch_space_insertion() => {
                self.touch_grid_space(effects)?;
            }
            Key::Space | Key::Return if self.state.touch_phonetic.grid.target.is_some() => {
                self.select_absolute(self.selected_index(), effects)?;
            }
            Key::Space => {
                if let Some(query) = self.touch_first_tone_query() {
                    if self.state.smart.complete_touch_reading(
                        &self.database,
                        &query,
                        &self.config.smart,
                        effects,
                    )? {
                        self.clear_touch_phonetic();
                    }
                } else if self.state.touch_phonetic.grid.retained_preview.is_some() {
                    self.accept_touch_grid_prefix(effects)?;
                } else if !self.state.touch_phonetic.suggestions.is_empty() {
                    self.select_touch_suggestion(self.selected_index(), false, effects)?;
                } else {
                    effects.beep = true;
                }
            }
            Key::Return => {
                if let Some(preview) = &self.state.touch_phonetic.grid.retained_preview {
                    if preview.consumed == self.state.touch_phonetic.raw.len() {
                        self.finish_touch_grid(false, effects);
                    } else {
                        self.accept_touch_grid_prefix(effects)?;
                    }
                } else if self.state.touch_phonetic.suggestions.is_empty() {
                    effects.beep = true;
                } else {
                    self.select_touch_suggestion(self.selected_index(), false, effects)?;
                    if !self.touch_phonetic_pending() {
                        self.finish(effects);
                    }
                }
            }
            Key::PageUp => self.page(-1, effects),
            Key::PageDown => self.page(1, effects),
            Key::Up => self.move_highlight(-1, effects),
            Key::Down => self.move_highlight(1, effects),
            _ => effects.beep = true,
        }
        Ok(())
    }

    fn traditional_query(
        &mut self,
        key: &str,
        punctuation: bool,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let mut values = self.database.lookup_table(Table::Traditional, key)?;
        values.retain(|text| self.candidate_filter.accepts(text));
        self.clear_candidates();
        if values.is_empty() {
            effects.beep = true;
            return Ok(());
        }
        if values.len() == 1 {
            self.commit(&values[0], effects);
            return Ok(());
        }
        self.state.preview = values.first().cloned();
        self.state.candidates = values;
        self.state.page_size = self.selection_keys()?.len();
        self.state.final_candidates = true;
        if punctuation {
            self.state.reading.clear();
        }
        Ok(())
    }
    fn table_query(&mut self, final_query: bool, effects: &mut Effects) -> Result<(), EngineError> {
        let options = self.options();
        let result = table::candidates_with_filter(
            &self.database,
            self.config.method.table(),
            &self.state.code,
            TableQueryOptions {
                prefix: options.realtime && options.prefix,
                punctuation: options.punctuation,
                wildcards: Some(options.wildcard_symbols(self.config.method)),
            },
            &self.candidate_filter,
        )?;
        self.clear_candidates();
        self.state.final_candidates = final_query;
        let mut values = result.values;
        self.state.table_exact = result.exact.iter().cloned().collect();
        if self.table_learning_enabled() {
            let count = result.exact.len();
            let mut exact = values.drain(..count).collect::<Vec<_>>();
            let available: HashSet<String> = exact.iter().cloned().collect();
            let mut learned: Vec<_> = self
                .state
                .user_data
                .table
                .iter()
                .filter(|row| {
                    row.method == self.method_name()
                        && row.code == self.state.code
                        && available.contains(&row.current)
                })
                .collect();
            learned.sort_by_key(|row| std::cmp::Reverse(row.count));
            let mut seen = HashSet::new();
            let mut sorted = Vec::new();
            for row in learned {
                if seen.insert(row.current.clone()) {
                    sorted.push(row.current.clone());
                }
            }
            sorted.extend(exact.drain(..).filter(|text| !seen.contains(text)));
            sorted.extend(values);
            values = sorted;
        }
        if values.is_empty() {
            effects.beep = final_query;
            if final_query && options.clear_on_error && !options.realtime {
                self.clear_composition();
            }
            return Ok(());
        }
        if values.len() == 1 && final_query {
            self.commit(&values[0], effects);
            return Ok(());
        }
        self.state.page_size = self.selection_keys()?.len().min(values.len());
        self.state.candidates = values;
        Ok(())
    }
    fn dictionary_key(&self, character: char) -> Result<bool, EngineError> {
        if matches!(
            self.config.method,
            InputMethod::Cangjie | InputMethod::Simplex
        ) && self
            .options()
            .wildcard_symbols(self.config.method)
            .contains(character)
        {
            return Ok(true);
        }
        Ok(!self
            .database
            .lookup_table(
                self.config.method.table(),
                &format!("__property_keyname-{character}"),
            )?
            .is_empty())
    }
    fn character(
        &mut self,
        character: char,
        modifiers: Modifiers,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        if modifiers.release {
            effects.handled = false;
            return Ok(());
        }
        if character == ' ' {
            return self.key(Key::Space, modifiers, effects);
        }
        if self.config.method == InputMethod::Smart {
            if self.touch_phonetic_pending() && !self.desktop_phonetics_enabled() {
                self.accept_touch_grid_prefix(effects)?;
                self.clear_touch_phonetic();
            }
            if self.state.touch_phonetic.grid.target.is_some() {
                self.clear_candidates();
            }
            return self.smart_character(character, modifiers, effects);
        }
        if modifiers.control || modifiers.alt || modifiers.command {
            if !self.state.english
                && self.config.method == InputMethod::Traditional
                && self.empty()
                && modifiers.control
                && !modifiers.command
                && !modifiers.keypad
            {
                let name = if modifiers.alt {
                    format!("_ctrl_opt_{character}")
                } else if character == '0' || character == '1' {
                    "_punctuation_list".to_owned()
                } else {
                    format!("_ctrl_{character}")
                };
                if !self
                    .database
                    .lookup_table(Table::Traditional, &name)?
                    .is_empty()
                {
                    return self.traditional_query(&name, true, effects);
                }
            }
            effects.handled = !self.state.english
                && !modifiers.keypad
                && self.config.method == InputMethod::Traditional
                && !self.empty();
            effects.beep = effects.handled;
            return Ok(());
        }
        if self.state.english {
            effects
                .commit
                .push_str(&self.render_output(&character.to_string()));
            return Ok(());
        }
        // Literal keypad input bypasses parsing, including when a
        // candidate panel or unfinished reading is visible. Global Num Lock
        // state alone has no bearing on ordinary keyboard input.
        if modifiers.keypad && self.config.behaviors.literal_keypad {
            self.finish(effects);
            effects
                .commit
                .push_str(&self.render_output(&character.to_string()));
            return Ok(());
        }
        let ignore_caps = self.config.behaviors.ignore_caps_lock_in_chinese;
        let character = if ignore_caps && !modifiers.shift {
            character.to_ascii_lowercase()
        } else {
            character
        };
        if (modifiers.caps_lock && !ignore_caps)
            || (modifiers.shift && character.is_ascii_alphabetic())
        {
            self.clear_composition();
            effects
                .commit
                .push_str(&self.render_output(&character.to_string()));
            return Ok(());
        }
        // Physical candidate keys select; touch phonetic keys continue a reading.
        if !self.state.candidates.is_empty()
            && (self.config.profile != BehaviorProfile::Touch
                || self.config.method != InputMethod::Traditional)
        {
            if let Some(index) = self
                .selection_keys()?
                .chars()
                .position(|key| key == character)
            {
                let absolute = self.state.page * self.state.page_size + index;
                if index < self.state.page_size && absolute < self.state.candidates.len() {
                    return self.select_absolute(absolute, effects);
                }
                effects.beep = true;
                return Ok(());
            }
        }
        if self.config.method != InputMethod::Traditional {
            return self.table_character(character, effects);
        }
        // A candidate continuation is accepted by the current reading buffer,
        // not merely by the layout's alphabet. In particular, Hanyu Pinyin
        // rejects new letters after a tone marker until selection/cancellation.
        let valid = !character.is_ascii_uppercase()
            && if self.state.candidates.is_empty() {
                self.config.layout.is_reading_key(character)
            } else {
                self.state.reading.clone().combine(character)
            };
        if valid {
            if !self.state.candidates.is_empty() {
                self.select_absolute(self.selected_index(), effects)?;
            }
            self.clear_candidates();
            if self.state.reading.combine(character) && self.state.reading.has_tone_marker() {
                let query = self.state.reading.query_key();
                self.traditional_query(&query, false, effects)?;
            }
            return Ok(());
        }
        if !self.state.reading.is_empty() && self.state.candidates.is_empty() {
            effects.beep = true;
            return Ok(());
        }
        let names = [
            format!(
                "_punctuation_{}_{}",
                layout_name(self.config.layout),
                character
            ),
            format!("_punctuation_{character}"),
        ];
        for name in names {
            if !self
                .database
                .lookup_table(Table::Traditional, &name)?
                .is_empty()
            {
                if !self.state.candidates.is_empty() {
                    self.select_absolute(self.selected_index(), effects)?;
                }
                return self.traditional_query(&name, true, effects);
            }
        }
        if !self.state.candidates.is_empty() {
            effects.beep = true;
            return Ok(());
        }
        effects
            .commit
            .push_str(&self.render_output(&character.to_string()));
        Ok(())
    }
    fn smart_character(
        &mut self,
        mut character: char,
        mut modifiers: Modifiers,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        let shortcut = modifiers.control || modifiers.alt || modifiers.command;
        if shortcut && (self.state.english || modifiers.keypad) {
            effects.handled = false;
            return Ok(());
        }
        if self.state.english {
            effects.commit.push(character);
            return Ok(());
        }
        if modifiers.keypad && self.config.behaviors.literal_keypad {
            self.finish(effects);
            self.state
                .smart
                .note_committed_literal(&character.to_string());
            effects.commit.push(character);
            return Ok(());
        }
        if self.config.behaviors.ignore_caps_lock_in_chinese {
            if !modifiers.shift {
                character = character.to_ascii_lowercase();
            }
            modifiers.caps_lock = false;
        }
        if !self.state.candidates.is_empty() {
            if !shortcut {
                if let Some(index) = self
                    .selection_keys()?
                    .chars()
                    .position(|key| key == character)
                    .filter(|_| !modifiers.shift)
                {
                    let absolute = self.state.page * self.state.page_size + index;
                    if index < self.state.page_size && absolute < self.state.candidates.len() {
                        return self.select_absolute(absolute, effects);
                    }
                }
            }
            effects.beep = true;
            return Ok(());
        }
        if self.desktop_phonetics_enabled() {
            if !shortcut
                && !modifiers.caps_lock
                && !character.is_ascii_uppercase()
                && !(modifiers.shift && character.is_ascii_alphabetic())
                && self.config.layout.is_reading_key(character)
                && self.state.smart.touch_reading_keys().is_empty()
            {
                self.state.smart.cancel_phrase_mark();
                return self.push_phonetic_key(character, effects);
            }
            if self.touch_phonetic_pending() {
                if shortcut
                    && !(self.touch_grid_preview().is_some_and(|preview| {
                        preview.consumed == self.state.touch_phonetic.raw.len()
                    }) && self.state.smart.has_control_punctuation(
                        &self.database,
                        character,
                        modifiers,
                    )?)
                {
                    effects.beep = true;
                    return Ok(());
                }
                if !self.resolve_desktop_phonetics(effects)? {
                    return Ok(());
                }
            }
        }
        self.state.smart.character(
            &self.database,
            character,
            modifiers,
            &self.config.smart,
            effects,
        )
    }
    fn direct_text(&mut self, text: &str, effects: &mut Effects) -> Result<(), EngineError> {
        if self.config.method == InputMethod::Smart {
            if self.touch_phonetic_pending() {
                self.accept_touch_grid_prefix(effects)?;
                self.clear_touch_phonetic();
            }
            self.state
                .smart
                .direct_text(&self.database, text, &self.config.smart, effects)?;
            self.clear_candidates();
        } else {
            self.clear_composition();
            effects.commit.push_str(text);
        }
        Ok(())
    }
    fn table_character(
        &mut self,
        character: char,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        if !self.dictionary_key(character)? {
            if self.empty() {
                effects
                    .commit
                    .push_str(&self.render_output(&character.to_string()));
            } else {
                effects.beep = true;
            }
            return Ok(());
        }
        let options = self.options();
        if !self.state.candidates.is_empty()
            && (!options.realtime || self.state.code.len() >= options.maximum(self.config.method))
        {
            self.commit_highlighted_without_learning(effects)?;
        }
        if self.state.code.len() >= options.maximum(self.config.method) {
            effects.beep = true;
            return Ok(());
        }
        self.state.code.push(character);
        self.clear_candidates();
        let end_keys = self
            .database
            .lookup_table(self.config.method.table(), "__property_endkey")?;
        let wildcard = self.state.code.len() > 1
            && options
                .wildcard_symbols(self.config.method)
                .contains(character);
        let final_query = (!wildcard
            && end_keys
                .first()
                .is_some_and(|keys| keys.contains(character)))
            || (options.query_at_maximum
                && self.state.code.len() >= options.maximum(self.config.method));
        let prefix_preview = options.realtime
            && options.prefix
            && self.config.method == InputMethod::Cangjie
            && table::is_cangjie_code(&self.state.code);
        if final_query || options.realtime {
            self.table_query(final_query && !prefix_preview, effects)?;
        }
        Ok(())
    }
    fn key(
        &mut self,
        key: Key,
        mut modifiers: Modifiers,
        effects: &mut Effects,
    ) -> Result<(), EngineError> {
        if self.config.behaviors.ignore_caps_lock_in_chinese && !self.state.english {
            modifiers.caps_lock = false;
        }
        if modifiers.release {
            effects.handled = false;
            return Ok(());
        }
        if modifiers.control || modifiers.alt || modifiers.command {
            if matches!(
                self.config.method,
                InputMethod::Smart | InputMethod::Traditional
            ) && !self.state.english
                && !modifiers.keypad
                && !self.empty()
            {
                effects.beep = true;
            } else {
                effects.handled = false;
            }
            return Ok(());
        }
        if self.touch_phonetic_pending() {
            if self.desktop_phonetics_enabled() {
                return self.desktop_phonetic_key(key, modifiers, effects);
            }
            return self.touch_phonetic_key(key, effects);
        }
        if self.config.method == InputMethod::Smart && self.state.candidates.is_empty() {
            let was_empty = self.state.smart.is_empty();
            self.state
                .smart
                .key(&self.database, key, modifiers, &self.config.smart, effects)?;
            if was_empty && !effects.handled && self.config.profile == BehaviorProfile::Touch {
                match key {
                    Key::Space => {
                        effects.handled = true;
                        effects.commit.push(' ');
                    }
                    Key::Backspace => {
                        effects.handled = true;
                        effects.delete_backward = true;
                    }
                    Key::Return => {
                        effects.handled = true;
                        effects.send_return = true;
                    }
                    _ => {}
                }
            }
            return Ok(());
        }
        if self.config.method == InputMethod::Smart {
            if matches!(key, Key::Escape) && !modifiers.shift {
                self.clear_candidates();
                return Ok(());
            }
            if matches!(key, Key::Return) && !modifiers.shift {
                return self.select_absolute(self.selected_index(), effects);
            }
            if !matches!(
                key,
                Key::Space
                    | Key::Left
                    | Key::Right
                    | Key::Up
                    | Key::Down
                    | Key::Home
                    | Key::End
                    | Key::PageUp
                    | Key::PageDown
            ) {
                effects.beep = true;
                return Ok(());
            }
        }
        if modifiers.shift
            && !self.state.candidates.is_empty()
            && matches!(
                key,
                Key::Left
                    | Key::Right
                    | Key::Up
                    | Key::Down
                    | Key::Home
                    | Key::End
                    | Key::PageUp
                    | Key::PageDown
            )
        {
            self.block_edit(effects);
            return Ok(());
        }
        match key {
            Key::Return | Key::Space => {
                if self.state.english || self.empty() {
                    if matches!(key, Key::Space) {
                        effects.commit.push_str(&self.render_output(" "));
                    } else if self.config.profile == BehaviorProfile::Touch {
                        effects.send_return = true;
                    } else {
                        effects.handled = false;
                    }
                } else if !self.state.candidates.is_empty() {
                    if matches!(key, Key::Space)
                        && matches!(
                            self.config.method,
                            InputMethod::Cangjie | InputMethod::Simplex
                        )
                        && self.options().space_as_first_selection_key
                    {
                        self.select_absolute(self.state.page * self.state.page_size, effects)?;
                    } else if matches!(key, Key::Return)
                        || (matches!(
                            self.config.method,
                            InputMethod::Cangjie | InputMethod::Simplex
                        ) && self.options().space_commits_first(self.config.method)
                            && self.page_count() == 1)
                    {
                        let selected = if matches!(key, Key::Space) {
                            0
                        } else {
                            self.selected_index()
                        };
                        self.select_absolute(selected, effects)?;
                    } else {
                        self.page(1, effects);
                    }
                } else if self.config.method == InputMethod::Traditional {
                    let query = self.state.reading.query_key();
                    self.traditional_query(&query, false, effects)?;
                } else {
                    self.table_query(true, effects)?;
                }
            }
            Key::Backspace => {
                if self.empty() {
                    effects.handled = self.config.profile == BehaviorProfile::Touch;
                    effects.delete_backward = effects.handled;
                } else {
                    self.clear_candidates();
                    if self.config.method == InputMethod::Traditional {
                        self.state.reading.backspace();
                    } else {
                        self.state.code.pop();
                        if self.options().realtime && !self.state.code.is_empty() {
                            self.table_query(false, effects)?;
                        }
                    }
                    effects.discard_composition =
                        self.state.reading.is_empty() && self.state.code.is_empty();
                }
            }
            Key::Escape => {
                if self.empty() {
                    effects.handled = false;
                } else {
                    self.clear_composition();
                }
            }
            Key::PageUp | Key::Left => {
                if self.state.candidates.is_empty() {
                    self.block_edit(effects);
                } else {
                    self.page(-1, effects);
                }
            }
            Key::PageDown | Key::Right => {
                if self.state.candidates.is_empty() {
                    self.block_edit(effects);
                } else {
                    self.page(1, effects);
                }
            }
            Key::Up => {
                if self.state.candidates.is_empty() {
                    self.block_edit(effects);
                } else {
                    self.move_highlight(-1, effects);
                }
            }
            Key::Down => {
                if self.state.candidates.is_empty() {
                    self.block_edit(effects);
                } else {
                    self.move_highlight(1, effects);
                }
            }
            Key::Home | Key::End => {
                if self.state.candidates.is_empty() {
                    self.block_edit(effects);
                } else {
                    let index = if matches!(key, Key::Home) {
                        0
                    } else {
                        self.state.candidates.len() - 1
                    };
                    self.state.page = index / self.state.page_size;
                    self.state.highlight = index % self.state.page_size;
                }
            }
            Key::Delete | Key::Tab => self.block_edit(effects),
        }
        Ok(())
    }
    fn block_edit(&self, effects: &mut Effects) {
        effects.handled = !self.empty();
        effects.beep = effects.handled;
    }
}
fn layout_name(layout: BopomofoLayout) -> &'static str {
    match layout {
        BopomofoLayout::Standard => "Standard",
        BopomofoLayout::Hsu => "Hsu",
        BopomofoLayout::ETen => "ETen",
        BopomofoLayout::ETen26 => "ETen26",
        BopomofoLayout::HanyuPinyin => "HanyuPinyin",
    }
}

fn validate_user_phrase(qstring: &str, text: &str) -> Result<(), EngineError> {
    let count = text.chars().count();
    let valid = (1..=8).contains(&count)
        && !text.chars().any(char::is_control)
        && qstring.is_ascii()
        && qstring.len() == count * 2
        && qstring.as_bytes().chunks_exact(2).all(|part| {
            std::str::from_utf8(part)
                .ok()
                .and_then(BopomofoSyllable::from_query_key)
                .is_some_and(|syllable| {
                    syllable
                        .display_text()
                        .chars()
                        .any(|ch| ('\u{3105}'..='\u{3129}').contains(&ch))
                })
        });
    if valid {
        Ok(())
    } else {
        Err(EngineError::InvalidInput(
            "user phrase needs 1..8 characters and matching canonical phonetic query keys".into(),
        ))
    }
}

#[cfg(test)]
mod edge_contracts {
    use super::*;

    fn input(method: InputMethod) -> InputSession {
        InputSession::open(
            crate::test_support::model_path(),
            SessionConfig {
                method,
                ..SessionConfig::default()
            },
        )
        .unwrap()
    }

    fn type_keys(input: &mut InputSession, keys: &str) -> SessionSnapshot {
        let mut snapshot = input.snapshot();
        for key in keys.chars() {
            snapshot = input.apply(InputOperation::character(key)).unwrap();
        }
        snapshot
    }

    fn state(input: &InputSession) -> serde_json::Value {
        serde_json::to_value(input.snapshot()).unwrap()
    }

    #[test]
    fn smart_startup_primes_the_live_session_without_composition_or_learning() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        use std::sync::Arc;

        let open = |prime_smart_mandarin| {
            let calls = Arc::new(AtomicUsize::new(0));
            let observed = Arc::clone(&calls);
            let session = InputSession::open_with_candidate_filter(
                crate::test_support::model_path(),
                SessionConfig {
                    method: InputMethod::Smart,
                    prime_smart_mandarin,
                    learning: LearningOptions {
                        candidate_overrides: true,
                        bigrams: true,
                        ..LearningOptions::default()
                    },
                    ..SessionConfig::default()
                },
                CandidateFilter::new(move |_| {
                    observed.fetch_add(1, Ordering::Relaxed);
                    true
                }),
            )
            .unwrap();
            (session, calls)
        };
        let (mut primed, primed_calls) = open(true);
        let (mut plain, plain_calls) = open(false);
        let during_startup = primed_calls.load(Ordering::Relaxed);
        assert!(
            during_startup > 0,
            "startup traverses the model and font filter"
        );
        assert_eq!(plain_calls.load(Ordering::Relaxed), 0);
        assert_eq!(state(&primed), state(&plain));
        assert_eq!(primed.user_data().unwrap(), plain.user_data().unwrap());

        for key in "fu6fu6gj bj4z83".chars() {
            let ready = primed.apply(InputOperation::character(key)).unwrap();
            let reference = plain.apply(InputOperation::character(key)).unwrap();
            assert_eq!(
                serde_json::to_value(ready).unwrap(),
                serde_json::to_value(reference).unwrap()
            );
        }
        assert_eq!(primed.snapshot().readings.len(), 5);
        assert!(
            primed_calls.load(Ordering::Relaxed) - during_startup
                < plain_calls.load(Ordering::Relaxed)
        );
    }

    #[test]
    fn rejected_startup_sample_leaves_the_real_layout_and_first_key_intact() {
        let mut primed = InputSession::open_with_candidate_filter(
            crate::test_support::model_path(),
            SessionConfig {
                prime_smart_mandarin: true,
                method: InputMethod::Smart,
                layout: BopomofoLayout::ETen,
                ..SessionConfig::default()
            },
            // The first reading can enter the graph before the next reading fails.
            CandidateFilter::new(|candidate| candidate == "琦"),
        )
        .unwrap();
        assert!(primed.snapshot().visible_text.is_empty());
        let first = primed.apply(InputOperation::character('n')).unwrap();
        assert_eq!(first.visible_text, "ㄋ");
        assert!(first.effects.commit.is_empty());
    }

    #[test]
    fn startup_preparation_survives_changed_phrase_publication_while_idle() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        use std::sync::Arc;

        let calls = Arc::new(AtomicUsize::new(0));
        let observed = Arc::clone(&calls);
        let mut input = InputSession::open_with_candidate_filter(
            crate::test_support::model_path(),
            SessionConfig {
                method: InputMethod::Smart,
                prime_smart_mandarin: true,
                ..SessionConfig::default()
            },
            CandidateFilter::new(move |_| {
                observed.fetch_add(1, Ordering::Relaxed);
                true
            }),
        )
        .unwrap();
        let published = InputOperation::ReplaceUserPhrases {
            phrases: vec![Unigram {
                qstring: crate::reading_codec::encode_reading("ㄑㄧˊ,ㄑㄧˊ", &Default::default())
                    .unwrap()
                    .qstring,
                current: "琦琦".into(),
                probability: -1.0,
                backoff: 0.0,
            }],
        };
        let initial_view = input.snapshot();
        let startup_calls = calls.load(Ordering::Relaxed);
        let snapshot = input.apply(published.clone()).unwrap();
        let published_calls = calls.load(Ordering::Relaxed);
        assert!(published_calls > startup_calls);
        assert_eq!(snapshot.visible_text, initial_view.visible_text);
        assert!(snapshot.effects.commit.is_empty());
        assert_eq!(input.user_data().unwrap().phrases[0].current, "琦琦");

        input.apply(published).unwrap();
        assert_eq!(calls.load(Ordering::Relaxed), published_calls);
        let first = input.apply(InputOperation::character('s')).unwrap();
        let first_calls = calls.load(Ordering::Relaxed);
        assert_eq!(first.visible_text, "ㄋ");
        let active = input
            .apply(InputOperation::ReplaceUserPhrases { phrases: vec![] })
            .unwrap();
        assert_eq!(active.visible_text, first.visible_text);
        assert!(active.effects.commit.is_empty());
        assert_eq!(calls.load(Ordering::Relaxed), first_calls);
    }

    #[test]
    fn rejected_direct_text_and_smart_only_operations_preserve_table_input() {
        let mut input = input(InputMethod::Traditional);
        type_keys(&mut input, "su");
        let before = state(&input);
        for operation in [
            InputOperation::DirectText {
                text: String::new(),
            },
            InputOperation::DirectText {
                text: "甲\0乙".into(),
            },
            InputOperation::OpenCandidates { index: 0 },
            InputOperation::CloseCandidates,
            InputOperation::Select { index: 0 },
        ] {
            let error = input.apply(operation).unwrap_err();
            assert!(matches!(error, EngineError::InvalidInput(_)));
            assert!(!error.to_string().is_empty());
            assert_eq!(state(&input), before);
        }
    }

    #[test]
    fn unused_last_page_keys_never_select_a_different_candidate() {
        for method in [InputMethod::Traditional, InputMethod::Smart] {
            let mut input = InputSession::open(
                crate::test_support::model_path(),
                SessionConfig {
                    method,
                    smart: SmartOptions {
                        candidate_selection_keys: Some("123".into()),
                        ..SmartOptions::default()
                    },
                    ..SessionConfig::default()
                },
            )
            .unwrap();
            type_keys(&mut input, "su3");
            if method == InputMethod::Smart {
                input
                    .apply(InputOperation::OpenCandidates { index: 0 })
                    .unwrap();
            }
            let panel = input.snapshot();
            input
                .apply(InputOperation::Page {
                    delta: panel.page_count as i32 - 1,
                })
                .unwrap();
            let panel = input.snapshot();
            assert!(panel.displayed_candidates.len() < panel.page_size);
            let before = state(&input);
            let unused_key = if method == InputMethod::Smart {
                '3'
            } else {
                '9'
            };
            let after = input.apply(InputOperation::character(unused_key)).unwrap();
            assert!(after.effects.handled);
            assert!(after.effects.beep);
            assert!(after.effects.commit.is_empty());
            assert_eq!(state(&input), before);
        }
    }

    #[test]
    fn home_and_end_move_to_full_candidate_list_edges_without_committing() {
        let mut input = input(InputMethod::Traditional);
        let panel = type_keys(&mut input, "su3");
        assert!(panel.page_count > 1);
        let end = input.apply(InputOperation::key(Key::End)).unwrap();
        assert_eq!(end.page, end.page_count - 1);
        assert_eq!(
            end.highlight,
            Some((end.candidates.len() - 1) % end.page_size)
        );
        assert!(end.effects.commit.is_empty());
        assert_eq!(end.candidates, panel.candidates);
        let home = input.apply(InputOperation::key(Key::Home)).unwrap();
        assert_eq!(home.page, 0);
        assert_eq!(home.highlight, Some(0));
        assert!(home.effects.commit.is_empty());
        assert_eq!(home.candidates, panel.candidates);
    }

    #[test]
    fn traditional_control_punctuation_uses_the_existing_dictionary_commands() {
        let mut input = input(InputMethod::Traditional);
        let panel = input
            .apply(InputOperation::Character {
                text: "[".into(),
                modifiers: Modifiers {
                    control: true,
                    ..Modifiers::default()
                },
            })
            .unwrap();
        assert_eq!(panel.candidates, ["「", "『", "《", "〈", "【", "〔", "｛"]);
        assert!(panel.phonetic.is_empty());
        input.apply(InputOperation::Reset).unwrap();
        let direct = input
            .apply(InputOperation::Character {
                text: ",".into(),
                modifiers: Modifiers {
                    control: true,
                    alt: true,
                    ..Modifiers::default()
                },
            })
            .unwrap();
        assert_eq!(direct.effects.commit, "，");
        assert!(direct.effects.handled);
        let list = input
            .apply(InputOperation::Character {
                text: "0".into(),
                modifiers: Modifiers {
                    control: true,
                    ..Modifiers::default()
                },
            })
            .unwrap();
        assert!(!list.candidates.is_empty());
        assert!(list.phonetic.is_empty());
        assert!(list.effects.commit.is_empty());
    }

    #[test]
    fn punctuation_preserves_incomplete_readings_and_accepts_only_the_visible_highlight() {
        let mut input = input(InputMethod::Traditional);
        type_keys(&mut input, "su");
        let before = state(&input);
        let blocked = input.apply(InputOperation::character('!')).unwrap();
        assert!(blocked.effects.beep);
        assert!(blocked.effects.commit.is_empty());
        assert_eq!(state(&input), before);
        input.apply(InputOperation::character('3')).unwrap();
        input
            .apply(InputOperation::MoveHighlight { delta: 1 })
            .unwrap();
        let punctuation = input.apply(InputOperation::character('+')).unwrap();
        assert_eq!(punctuation.effects.commit, "妳");
        assert_eq!(punctuation.candidates, ["＋", "＝"]);
        assert!(punctuation.phonetic.is_empty());
        assert_eq!(punctuation.page, 0);
        assert_eq!(punctuation.highlight, Some(0));
    }

    #[test]
    fn table_edit_keys_leave_empty_hosts_alone_and_escape_cancels_pending_roots() {
        let mut input = input(InputMethod::Cangjie);
        for key in [
            Key::Left,
            Key::Right,
            Key::Up,
            Key::Down,
            Key::Home,
            Key::End,
            Key::PageUp,
            Key::PageDown,
            Key::Escape,
            Key::Return,
        ] {
            let empty = input.apply(InputOperation::key(key)).unwrap();
            assert!(!empty.effects.handled, "{key:?}");
            assert!(!empty.effects.beep);
            assert!(empty.effects.commit.is_empty());
        }
        let pending = type_keys(&mut input, "hk");
        for key in [
            Key::Left,
            Key::Right,
            Key::Up,
            Key::Down,
            Key::Home,
            Key::End,
            Key::PageUp,
            Key::PageDown,
        ] {
            let blocked = input.apply(InputOperation::key(key)).unwrap();
            assert!(blocked.effects.handled, "{key:?}");
            assert!(blocked.effects.beep);
            assert_eq!(blocked.code, pending.code);
            assert_eq!(blocked.composition, pending.composition);
        }
        let released = input
            .apply(InputOperation::Key {
                key: Key::Escape,
                modifiers: Modifiers {
                    release: true,
                    ..Modifiers::default()
                },
            })
            .unwrap();
        assert!(!released.effects.handled);
        assert_eq!(released.code, pending.code);
        let escaped = input.apply(InputOperation::key(Key::Escape)).unwrap();
        assert!(escaped.effects.handled);
        assert!(escaped.code.is_empty());
        assert!(escaped.composition.is_empty());
        assert!(escaped.effects.commit.is_empty());
    }
}
