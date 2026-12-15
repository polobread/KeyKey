#include "KeyKeyEngine.h"
#include "../../Shared/KeypadCandidateSelection.h"

#include <mutex>
#include <algorithm>
#include <utility>
#include <cstdlib>
#include <map>
#include <fstream>
#include <iterator>

#include "ModuleState.h"
#include "Diagnostics.h"
#include "FrontendSettings.h"
#include "InputMethods.h"
#include "SharedFileAccess.h"
#include "GuanyinmaWindowsAdapter.h"

#include "OpenVanilla.h"
#include "PlainVanilla.h"
#include "OVAFAssociatedPhrase.h"

namespace KeyKey::WindowsTsf {
namespace {

using namespace OpenVanilla;

constexpr char kSmartInputMethod[] = OVIMSMARTMANDARIN_IDENTIFIER;
constexpr char kTraditionalInputMethod[] = OVIMTRADITIONALMANDARIN_IDENTIFIER;
constexpr char kAssociatedPhraseFilter[] = OVAFASSOCIATEDPHRASE_IDENTIFIER;

// Keep legacy module logs under the Windows diagnostic switch as well.
class WindowsLogEmitter final : public PVLogEmitter {
public:
    void emitLog(const std::string& entry) override {
        if (DiagnosticsEnabled()) PVLogEmitter::emitLog(entry);
    }
};

class WindowsEncodingService final : public OVEncodingService {
public:
    bool codepointSupportedByEncoding(const std::string& codepoint,
                                      const std::string& encoding) override {
        // An empty encoding means the user has not enabled the Big-5-only
        // candidate restriction. Smart Mandarin passes this value to its
        // candidate filter, so rejecting it hides every Chinese character.
        if (encoding.empty() || encoding == "UTF-8") return true;
        if (encoding != "BIG-5") return false;

        const int wideLength = MultiByteToWideChar(
            CP_UTF8, MB_ERR_INVALID_CHARS, codepoint.data(),
            static_cast<int>(codepoint.size()), nullptr, 0);
        if (wideLength <= 0) return false;
        std::wstring wide(static_cast<size_t>(wideLength), L'\0');
        MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, codepoint.data(),
                            static_cast<int>(codepoint.size()), wide.data(),
                            wideLength);

        BOOL usedDefault = FALSE;
        const int encodedLength = WideCharToMultiByte(
            950, WC_NO_BEST_FIT_CHARS, wide.data(), wideLength, nullptr, 0,
            nullptr, &usedDefault);
        return encodedLength > 0 && !usedDefault;
    }

    bool codepointSupportedBySystem(const std::string&) override { return true; }

    const std::vector<std::string> supportedEncodings() override {
        return {"UTF-8", "BIG-5"};
    }

    bool isEncodingSupported(const std::string& encoding) override {
        return encoding == "UTF-8" || encoding == "BIG-5";
    }

    bool isEncodingConversionSupported(const std::string&,
                                       const std::string&) override {
        return false;
    }

    const std::pair<bool, std::string> convertEncoding(
        const std::string&, const std::string&, const std::string&) override {
        return {false, {}};
    }
};

class WindowsLoaderPolicy final : public PVLoaderPolicy {
public:
    explicit WindowsLoaderPolicy(std::string profileDirectory)
        : PVLoaderPolicy(std::vector<std::string>()),
          profileDirectory_(std::move(profileDirectory)) {}

    const std::string defaultDatabaseFileName() override { return "KeyKey.db"; }
    const std::string loaderIdentifier() override {
        return "com.polobread.chichi77-keykey.windows";
    }
    const std::string loaderName() override { return "chichi77 KeyKey"; }
    const std::vector<std::string> modulePackageFilePatterns() override { return {}; }
    const std::string propertyListPathForLoader() override {
        return OVPathHelper::PathCat(profileDirectory_, loaderIdentifier() + ".plist");
    }
    const std::string propertyListPathFromIdentifier(
        const std::string& identifier) override {
        return OVPathHelper::PathCat(profileDirectory_, moduleIdentifierPrefix(identifier) + ".plist");
    }

private:
    std::string profileDirectory_;
};

std::string TestProfileDirectory() {
    // Engine smoke tests use an isolated per-process profile. Production
    // processes have no override and keep the normal Roaming AppData paths.
    std::wstring path(32768, L'\0');
    const DWORD length = GetEnvironmentVariableW(
        L"KEYKEY_TSF_TEST_PROFILE_DIR", path.data(), static_cast<DWORD>(path.size()));
    if (!length || length >= path.size()) return {};
    path.resize(length);
    return OVUTF8::FromUTF16(path);
}

// PlainVanilla retains native buffers, panels and module preferences. These
// entries are metadata only; every input context is created by Guanyinma.
class WindowsGuanyinmaInputMethod final : public OVModule {
public:
    explicit WindowsGuanyinmaInputMethod(std::string identifier) : identifier_(std::move(identifier)) {}
    bool isInputMethod() const override { return true; }
    const std::string identifier() const override { return identifier_; }
private:
    const std::string identifier_;
};
class WindowsGuanyinmaPackage final : public OVModulePackage {
public:
    size_t numberOfModules(OVLoaderService*) override { return std::size(kInputMethods) + 1; }
    OVModule* moduleAtIndex(size_t index, OVLoaderService*) override {
        if (index < std::size(kInputMethods)) return new WindowsGuanyinmaInputMethod(kInputMethods[index].identifier);
        return index == std::size(kInputMethods) ? new OVAFAssociatedPhrase : nullptr;
    }
};

bool HasSmartMandarinData(OVSQLiteConnection* connection) {
    if (!connection || !connection->hasTable("unigrams") ||
        !connection->hasTable("bigrams")) return false;
    // Check the minimum usable row counts before TSF advises its key sink.
    std::unique_ptr<OVSQLiteStatement> present(connection->prepare(
        "SELECT EXISTS(SELECT 1 FROM unigrams LIMIT 1 OFFSET 999), "
        "EXISTS(SELECT 1 FROM bigrams)"));
    return present && present->step() == SQLITE_ROW &&
           present->intOfColumn(0) != 0 && present->intOfColumn(1) != 0;
}

std::wstring ModuleDirectory() {
    std::wstring path(32768, L'\0');
    const DWORD length = GetModuleFileNameW(g_module, path.data(),
                                            static_cast<DWORD>(path.size()));
    if (!length || length >= path.size()) return {};
    path.resize(length);
    const size_t separator = path.find_last_of(L"\\/");
    return separator == std::wstring::npos ? std::wstring() : path.substr(0, separator);
}

std::string FindDatabase() {
    const std::wstring root = ModuleDirectory();
    if (root.empty()) return {};

    const std::wstring candidates[] = {
        root + L"\\Databases\\KeyKey.db",
        root + L"\\KeyKey.db",
    };
    for (const auto& candidate : candidates) {
        const DWORD attributes = GetFileAttributesW(candidate.c_str());
        if (attributes != INVALID_FILE_ATTRIBUTES &&
            !(attributes & FILE_ATTRIBUTE_DIRECTORY)) {
            return OVUTF8::FromUTF16(candidate);
        }
    }
    return {};
}

// TSF owns adoption boundaries. A pending key must not let PlainVanilla's
// shouldEnter replace its sandwich because another service changed the loader.
class OrderedLoaderContext final : public PVLoaderContext {
public:
    OrderedLoaderContext(PVLoader* loader, OVEventHandlingContext* context, OVModule* associated,
        const std::string& modelPath)
        : PVLoaderContext(loader) {
        m_sandwich = new PVContextSandwich;
        m_sandwich->inputMethods.push_back(context);
        if (associated) {
            auto* phrases = CreateGuanyinmaWindowsAssociatedPhraseContext(associated, modelPath);
            if (phrases) m_sandwich->aroundFilters.push_back(phrases);
        }
        m_sandwich->prepareShortcutContexts();
    }
    void invalidate() override {} // This sandwich lives until its service's barrier.
    bool setHostCursor(const std::wstring& text, size_t cursor) {
        if (!m_sandwich || m_sandwich->inputMethods.empty()) return false;
        const bool changed = SetGuanyinmaWindowsHostCursor(m_sandwich->inputMethods.front(),
            text, cursor, m_readingText, m_composingText, m_candidateService, m_loader->loaderService());
        if (changed) m_focusedContext = nullptr; // set_cursor retires the old candidate owner.
        return changed;
    }
    void activate() override {
        m_candidateService->resetAll();
        m_sandwich->startAllContexts(m_loader->loaderService()); m_focusedContext=nullptr;
    }
    bool prepareSuspension() {
        if (!m_sandwich || m_sandwich->inputMethods.empty() ||
            !PrepareGuanyinmaWindowsResume(m_sandwich->inputMethods.front(),m_readingText,
                m_composingText,m_candidateService,m_loader->loaderService())) return false;
        m_focusedContext=nullptr;
        return true;
    }
    void deactivate() override {
        m_sandwich->stopAllContexts(m_loader->loaderService());
        m_candidateService->resetAll(); m_focusedContext=nullptr;
        // Do not save stale module settings over an external settings edit.
    }
protected:
    bool shouldEnter(OVLoaderService*,bool=false,bool=false) override {
        return m_loader && m_sandwich && !m_loader->locked();
    }
};

class EngineRuntime final {
public:
    EngineRuntime() {
        const std::string databasePath = FindDatabase();
        if (databasePath.empty()) {
            if (DiagnosticsEnabled()) OutputDebugStringW(L"chichi77 KeyKey TSF: Databases\\KeyKey.db was not found.\n");
            return;
        }

        database_.reset(OVSQLiteDatabaseService::Create(databasePath));
        if (!database_) {
            if (DiagnosticsEnabled()) OutputDebugStringW(L"chichi77 KeyKey TSF: unable to open KeyKey.db.\n");
            return;
        }
        if (!HasSmartMandarinData(database_->connection())) {
            if (DiagnosticsEnabled()) OutputDebugStringW(L"chichi77 KeyKey TSF: Smart Mandarin language model is missing.\n");
            return;
        }

        const std::string resourcePath = OVUTF8::FromUTF16(ModuleDirectory());
        OVPathInfo pathInfo;
        pathInfo.loadedPath = resourcePath;
        pathInfo.resourcePath = resourcePath;
        const std::string testProfileDirectory = TestProfileDirectory();
        pathInfo.writablePath = OVUTF8::FromUTF16(SettingsDirectory());
        if (pathInfo.writablePath.empty()) {
            if (DiagnosticsEnabled()) OutputDebugStringW(L"chichi77 KeyKey TSF: no accessible profile directory.\n");
            return;
        }
        OVDirectoryHelper::CheckDirectory(pathInfo.writablePath);

        if (testProfileDirectory.empty()) MigrateLegacyPreferences();
        policy_ = std::make_unique<WindowsLoaderPolicy>(pathInfo.writablePath);
        const std::wstring loaderPreferences = OVUTF16::FromUTF8(
            policy_->propertyListPathForLoader());
        const bool existingProfile =
            GetFileAttributesW(loaderPreferences.c_str()) != INVALID_FILE_ATTRIBUTES;
        service_ = std::make_unique<PVLoaderService>(
            "zh_TW", nullptr, database_.get(), &logEmitter_, &encodingService_);
        packages_ = std::make_unique<PVStaticModulePackageLoadingSystem>(pathInfo, true);

        auto* package = new WindowsGuanyinmaPackage;
        if (!package->initialize(&pathInfo, service_.get()) ||
            !packages_->addInitializedPackage("Guanyinma", package)) {
            package->finalize(); delete package; return;
        }

        std::vector<PVModulePackageLoadingSystem*> systems{packages_.get()};
        loader_ = std::make_unique<PVLoader>(policy_.get(), service_.get(), systems);
        // Keep the choice of existing users. A new profile starts with the
        // sentence composer when the cooked language model is available.
        if (!existingProfile) {
            loader_->setPrimaryInputMethod(kSmartInputMethod);
        }
        if (!loader_->isAroundFilterActivated(kAssociatedPhraseFilter)) {
            loader_->toggleAroundFilter(kAssociatedPhraseFilter);
        }
        loader_->syncSandwichConfig();
        for (const auto& method : kInputMethods) {
            auto* module = loader_->moduleWithName(method.identifier);
            if (module && module->isUsable()) {
                availableMethods_.push_back(method.identifier); modules_[method.identifier]=module;
            }
        }
        associated_=loader_->moduleWithName(kAssociatedPhraseFilter);
        for (const auto& method : availableMethods_) moduleRevisions_[method]=moduleRevision(method);
        moduleRevisions_[kAssociatedPhraseFilter]=moduleRevision(kAssociatedPhraseFilter);
        ready_ = !availableMethods_.empty();
    }

    PVLoaderService* service() const { return service_.get(); }
    bool keypadSelectionEnabled() const {
        return loader_ && loader_->configKeyValueMap().stringValueForKey("UseKeypadForCandidateSelection") == "true";
    }
    std::string moduleRevision(const std::string& method) const {
        if (!policy_) return {};
        std::string result;
        ReadSharedSettingsFile(OVUTF16::FromUTF8(policy_->propertyListPathFromIdentifier(method)),result);
        return result;
    }
    void syncNamedModule(const std::string& method) {
        if (!loader_) return;
        const auto revision=moduleRevision(method);
        if (moduleRevisions_[method]!=revision) {
            // forceSyncModuleConfigForNextRound only marks dirty. A cached,
            // non-primary module needs the actual load before start/stopSession.
            loader_->forceSyncModuleConfig(method);
            moduleRevisions_[method]=moduleRevision(method);
        }
    }
    PVLoaderContext* createOrderedContext(const std::string& method) {
        if (!ready_ || modules_.find(method) == modules_.end()) return nullptr;
        auto* context = CreateGuanyinmaWindowsContext(method, FindDatabase(), service_.get());
        return context ? new OrderedLoaderContext(loader_.get(), context, associated_, FindDatabase()) : nullptr;
    }
    void beginOrdered() { ++orderedInputs_; }
    void endOrdered() { if (orderedInputs_) --orderedInputs_; }
    bool hasOrderedInput() const { return orderedInputs_ != 0; }
    void syncSettings(bool barrier=false) {
        if (orderedInputs_ && !barrier) return;
        if (loader_) {
            loader_->syncLoaderConfig();
            // A changed file may retain its timestamp (copy/restore). Only
            // acknowledge its content after an actual named-module load.
            syncNamedModule(primaryInputMethod());
            syncNamedModule(kAssociatedPhraseFilter);
            loader_->syncSandwichConfig();
        }
    }
    std::string primaryInputMethod() const {
        return loader_ ? loader_->primaryInputMethod() : std::string();
    }
    bool selectInputMethod(const std::string& identifier) {
        if (!loader_ || std::find(availableMethods_.begin(), availableMethods_.end(),
                                 identifier) == availableMethods_.end()) return false;
        if (!orderedInputs_) loader_->syncLoaderConfig();
        loader_->setPrimaryInputMethod(identifier);
        return loader_->primaryInputMethod() == identifier;
    }
    bool isAvailable(const std::string& identifier) const {
        return std::find(availableMethods_.begin(), availableMethods_.end(), identifier) !=
               availableMethods_.end();
    }

private:
    std::unique_ptr<OVSQLiteDatabaseService> database_;
    WindowsEncodingService encodingService_;
    WindowsLogEmitter logEmitter_;
    std::unique_ptr<WindowsLoaderPolicy> policy_;
    std::unique_ptr<PVLoaderService> service_;
    std::unique_ptr<PVStaticModulePackageLoadingSystem> packages_;
    std::unique_ptr<PVLoader> loader_;
    bool ready_ = false;
    std::vector<std::string> availableMethods_;
    std::map<std::string,OVModule*> modules_;
    std::map<std::string,std::string> moduleRevisions_;
    OVModule* associated_=nullptr;
    unsigned orderedInputs_=0;
};

std::recursive_mutex g_runtimeMutex;
EngineRuntime* g_runtime = nullptr;
size_t g_runtimeSessions = 0;

EngineRuntime& Runtime() {
    // All callers hold g_runtimeMutex, which outlives individual runtimes.
    // Explicit cleanup avoids legacy destructors under DllMain's loader lock.
    if (!g_runtime) g_runtime = new EngineRuntime();
    return *g_runtime;
}

std::string CurrentInputMethodLocked() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    Runtime().syncSettings();
    return Runtime().primaryInputMethod();
}

unsigned int Modifiers(const KeyEvent& event) {
    unsigned int result = 0;
    if (event.alt) result |= OVKeyMask::Alt;
    if (event.control) result |= OVKeyMask::Ctrl;
    if (event.shift) result |= OVKeyMask::Shift;
    if (event.capsLock) result |= OVKeyMask::CapsLock;
    // The legacy OpenVanilla module treats NumLock as a property of a numpad
    // key, not as a global keyboard toggle. Windows reports the toggle for
    // every key; propagating it for the main keyboard makes Mandarin reject
    // all ordinary Bopomofo keys while Num Lock is on.
    if (event.numLock && event.virtualKey >= VK_NUMPAD0 &&
        event.virtualKey <= VK_DIVIDE) {
        result |= OVKeyMask::NumLock;
    }
    return result;
}

unsigned int SpecialKeyCode(UINT virtualKey) {
    switch (virtualKey) {
        case VK_BACK: return OVKeyCode::Backspace;
        case VK_DELETE: return OVKeyCode::Delete;
        case VK_UP: return OVKeyCode::Up;
        case VK_DOWN: return OVKeyCode::Down;
        case VK_LEFT: return OVKeyCode::Left;
        case VK_RIGHT: return OVKeyCode::Right;
        case VK_HOME: return OVKeyCode::Home;
        case VK_END: return OVKeyCode::End;
        case VK_PRIOR: return OVKeyCode::PageUp;
        case VK_NEXT: return OVKeyCode::PageDown;
        case VK_TAB: return OVKeyCode::Tab;
        case VK_ESCAPE: return OVKeyCode::Esc;
        case VK_SPACE: return OVKeyCode::Space;
        case VK_RETURN: return OVKeyCode::Return;
        case VK_F1: return OVKeyCode::F1;
        case VK_F2: return OVKeyCode::F2;
        case VK_F3: return OVKeyCode::F3;
        case VK_F4: return OVKeyCode::F4;
        case VK_F5: return OVKeyCode::F5;
        case VK_F6: return OVKeyCode::F6;
        case VK_F7: return OVKeyCode::F7;
        case VK_F8: return OVKeyCode::F8;
        case VK_F9: return OVKeyCode::F9;
        case VK_F10: return OVKeyCode::F10;
        default: return 0;
    }
}

char PrintableAsciiFromVirtualKey(const KeyEvent& event) {
    if (event.virtualKey >= 'A' && event.virtualKey <= 'Z') {
        const bool upper = event.shift != event.capsLock;
        return static_cast<char>((upper ? 'A' : 'a') + event.virtualKey - 'A');
    }
    if (event.virtualKey >= '0' && event.virtualKey <= '9') {
        static constexpr char shiftedDigits[] = ")!@#$%^&*(";
        return event.shift ? shiftedDigits[event.virtualKey - '0']
                           : static_cast<char>(event.virtualKey);
    }
    if (event.virtualKey >= VK_NUMPAD0 && event.virtualKey <= VK_NUMPAD9 &&
        event.numLock) {
        return static_cast<char>('0' + event.virtualKey - VK_NUMPAD0);
    }
    switch (event.virtualKey) {
        case VK_MULTIPLY: return '*';
        case VK_ADD: return '+';
        case VK_SUBTRACT: return '-';
        case VK_DIVIDE: return '/';
        case VK_DECIMAL: return event.numLock ? '.' : 0;
        case VK_SPACE: return ' ';
        case VK_OEM_1: return event.shift ? ':' : ';';
        case VK_OEM_PLUS: return event.shift ? '+' : '=';
        case VK_OEM_COMMA: return event.shift ? '<' : ',';
        case VK_OEM_MINUS: return event.shift ? '_' : '-';
        case VK_OEM_PERIOD: return event.shift ? '>' : '.';
        case VK_OEM_2: return event.shift ? '?' : '/';
        case VK_OEM_3: return event.shift ? '~' : '`';
        case VK_OEM_4: return event.shift ? '{' : '[';
        case VK_OEM_5: return event.shift ? '|' : '\\';
        case VK_OEM_6: return event.shift ? '}' : ']';
        case VK_OEM_7: return event.shift ? '"' : '\'';
        default: return 0;
    }
}

PVKeyImpl MakeKey(KeyEvent event) {
    const auto settings = LoadFrontendSettings();
    const bool shiftFollowsCaps = settings.ignoreCapsLockInChinese && settings.shiftFollowsCapsLock &&
        event.shift && !event.control && !event.alt;
    const bool capsLocked = event.capsLock;
    // This adapter handles Chinese input; TextService routes English text
    // separately. Normalize both the legacy modifier and key-position case,
    // leaving the actual Windows Caps Lock state and Shift behavior intact.
    if (settings.ignoreCapsLockInChinese) event.capsLock = false;
    const unsigned int modifiers = Modifiers(event);
    unsigned int keyCode = SpecialKeyCode(event.virtualKey);
    // Chinese physical key positions follow Shift; Caps Lock remains a modifier
    // for the core's literal path. English text is routed separately by TSF.
    KeyEvent position = event; position.capsLock = false;
    // Windows translates Backspace/Enter/Tab/Esc into control characters.
    // OVIMGeneric checks receivedString before its editing-key branches, so
    // attaching that text turns an editing key into an invalid radical.
    // Preserve special-key semantics; PVKeyImpl still supplies " " for Space.
    if (keyCode) return PVKeyImpl(keyCode, modifiers);
    std::string received;

    if (event.control && event.virtualKey >= 'A' && event.virtualKey <= 'Z') {
        keyCode = static_cast<unsigned int>('a' + event.virtualKey - 'A');
        received.assign(1, static_cast<char>(keyCode));
    } else if (const char character = PrintableAsciiFromVirtualKey(position)) {
        // Bopomofo is a key-position based layout. Prefer the Windows virtual
        // key over ToUnicodeEx, which can report an uppercase or localized
        // character while a Chinese TIP is active.
        keyCode = event.virtualKey >= 'A' && event.virtualKey <= 'Z'
            ? 'a' + event.virtualKey - 'A' : static_cast<unsigned char>(character);
        received.assign(1, static_cast<char>(keyCode));
        if (shiftFollowsCaps && capsLocked && event.virtualKey >= 'A' && event.virtualKey <= 'Z')
            received.assign(1, static_cast<char>(event.virtualKey));
    } else if (!event.text.empty() && event.text.size() == 1 &&
               event.text.front() >= 32 && event.text.front() < 127) {
        keyCode = static_cast<unsigned char>(event.text.front());
        received.assign(1, static_cast<char>(keyCode));
    } else if (!event.text.empty()) {
        received = OVUTF8::FromUTF16(event.text);
    }

    return received.empty() ? PVKeyImpl(keyCode, modifiers)
                            : PVKeyImpl(received, keyCode, modifiers);
}

bool IsNavigationOrEditingKey(UINT key) {
    switch (key) {
        case VK_BACK:
        case VK_DELETE:
        case VK_UP:
        case VK_DOWN:
        case VK_LEFT:
        case VK_RIGHT:
        case VK_HOME:
        case VK_END:
        case VK_PRIOR:
        case VK_NEXT:
        case VK_TAB:
        case VK_ESCAPE:
        case VK_SPACE:
        case VK_RETURN:
            return true;
        default:
            return false;
    }
}

void Snapshot(PVLoaderContext* context, EngineResult& result) {
    PVTextBuffer* composing = context->composingText();
    PVTextBuffer* reading = context->readingText();

    if (composing->isCommitted()) {
        result.committedText = OVUTF16::FromUTF8(composing->composedCommittedText());
        composing->finishCommit();
    }

    PVCombinedUTF16TextBuffer combined(*composing, *reading);
    result.compositionText = combined.wideComposedText();
    result.compositionCursor = static_cast<LONG>(combined.wideCursorPosition());

    auto* panel = dynamic_cast<PVOneDimensionalCandidatePanel*>(
        context->candidateService()->lastUsedPanel());
    if (panel && panel->isVisible()) {
        result.candidatesVisible = true;
        result.highlightedCandidate = panel->currentHightlightIndex();
        const size_t first = panel->currentPage() * panel->candidatesPerPage();
        const size_t count = panel->currentPageCandidateCount();
        OVCandidateList* list = panel->candidateList();
        result.candidates.reserve(count);
        for (size_t index = 0; index < count; ++index) {
            EngineCandidate candidate;
            candidate.selectionKey =
                OVUTF16::FromUTF8(panel->candidateKeyAtIndex(index).receivedString());
            candidate.text = OVUTF16::FromUTF8(list->candidateAtIndex(first + index));
            result.candidates.push_back(std::move(candidate));
        }
        panel->finishUpdate();
    }

    if (composing->shouldUpdate()) composing->finishUpdate();
    if (reading->shouldUpdate()) reading->finishUpdate();
}

}  // namespace

bool ShutdownEngineRuntime() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    if (g_runtimeSessions || (g_runtime && g_runtime->hasOrderedInput())) return false;
    delete g_runtime;
    g_runtime = nullptr;
    return true;
}

std::string CurrentInputMethod() { return CurrentInputMethodLocked(); }
std::string ObservedInputMethod() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    return LoadInputMethodPreference(Runtime().primaryInputMethod());
}
std::string EngineSettingsSignature(const std::string& method) {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    auto result = Runtime().moduleRevision(method);
    if (method == kSmartInputMethod) {
        const auto settings = LoadFrontendSettings();
        // The effective Shift override is loader policy; rebuild only at the
        // existing safe session boundary when that policy changes.
        result += settings.ignoreCapsLockInChinese && settings.shiftFollowsCapsLock
            ? "\nShiftFollowsCapsLock=true" : "\nShiftFollowsCapsLock=false";
    }
    return result;
}
void BeginOrderedEngineInput() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex); Runtime().beginOrdered();
}
void EndOrderedEngineInput() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex); Runtime().endOrdered();
}

bool IsInputMethodAvailable(const char* identifier) {
    if (!identifier) return false;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    return Runtime().isAvailable(identifier);
}

bool SelectInputMethod(const char* identifier) {
    if (!identifier) return false;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    return Runtime().selectInputMethod(identifier);
}

bool IsInputMethodControlKey(const KeyEvent& event) {
    return IsInputMethodControlKey(event,CurrentInputMethod());
}
bool IsInputMethodControlKey(const KeyEvent& event, const std::string& method) {
    if (!event.control) return false;
    if (IsTableInputMethod(method)) return false;

    const char character = PrintableAsciiFromVirtualKey(event);
    if (event.alt) {
        // _ctrl_opt_a through _ctrl_opt_z are all present. MakeKey normalizes
        // Ctrl+letter to lower case, including its Shift and Caps Lock forms.
        if (event.virtualKey >= 'A' && event.virtualKey <= 'Z') return true;

        // These are the only non-letter _ctrl_opt_* entries in the table.
        switch (character) {
            case ';':
            case '\'':
            case ',':
            case '.':
            case '/':
                return true;
            default:
                return false;
        }
    }

    switch (character) {
        // _ctrl_<punctuation>, including shifted variants that Windows can
        // distinguish by virtual key even though macOS cannot.
        case ',': case '.': case '<': case '>': case '?':
        case ';': case ':': case '\'': case '"': case '[': case ']':
        // Ctrl+0 and Ctrl+1 both open _punctuation_list.
        case '0': case '1':
            return true;
        default:
            return false;
    }
}

std::unique_ptr<KeyKeyEngineSession> KeyKeyEngineSession::Create() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    Runtime().syncSettings();
    auto result = std::unique_ptr<KeyKeyEngineSession>(new KeyKeyEngineSession(
        Runtime().createOrderedContext(Runtime().primaryInputMethod())));
    return result;
}
std::unique_ptr<KeyKeyEngineSession> KeyKeyEngineSession::CreateControlled(const std::string& method) {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    Runtime().syncSettings(true);
    Runtime().syncNamedModule(method);
    auto* context=Runtime().createOrderedContext(method);
    if (!context) return nullptr;
    auto result=std::unique_ptr<KeyKeyEngineSession>(new KeyKeyEngineSession(context));
    result->inputMethod_=method; result->controlled_=true;
    result->settingsSignature_=EngineSettingsSignature(method);
    return result;
}

KeyKeyEngineSession::KeyKeyEngineSession(PVLoaderContext* context) : context_(context) {
    if (context_) {
        std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
        inputMethod_ = Runtime().primaryInputMethod();
        context_->activate();
        settingsSignature_ = EngineSettingsSignature(inputMethod_);
    }
    ++g_runtimeSessions;
}

KeyKeyEngineSession::~KeyKeyEngineSession() {
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    --g_runtimeSessions;
    if (!context_) return;
    // Reconcile an externally reset learning database before stopSession can
    // save the old module's caches back. Retirement is an adoption boundary.
    Runtime().syncSettings(controlled_);
    if (controlled_) Runtime().syncNamedModule(inputMethod_);
    context_->deactivate();
    delete context_;
}

bool KeyKeyEngineSession::ready() const noexcept { return context_ != nullptr; }

bool KeyKeyEngineSession::hasComposition() const {
    if (!context_) return false;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    OVCandidatePanel* panel = context_->candidateService()->lastUsedPanel();
    return !context_->composingText()->isEmpty() || !context_->readingText()->isEmpty() ||
           (panel && panel->isVisible());
}

bool KeyKeyEngineSession::wantsKey(const KeyEvent& event) const {
    if (!context_) return false;
    // Application shortcuts must keep working while a candidate list or
    // reading composition is active. TextService handles the explicit
    // input-method shortcuts (such as Ctrl+Space) before asking the engine.
    if (event.control || event.alt) return false;
    if (hasComposition()) {
        return IsNavigationOrEditingKey(event.virtualKey) ||
               PrintableAsciiFromVirtualKey(event) != 0 || !event.text.empty();
    }
    // Like production TSF implementations, accept ordinary virtual keys even
    // when ToUnicodeEx returns no character for the active keyboard layout.
    // Otherwise TSF skips OnKeyDown and sends the raw key to the application.
    return PrintableAsciiFromVirtualKey(event) != 0 || !event.text.empty();
}

EngineResult KeyKeyEngineSession::handleKey(const KeyEvent& event) {
    EngineResult result;
    if (!context_) return result;

    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    if (!controlled_) Runtime().syncSettings();
    const std::string selectedMethod = Runtime().primaryInputMethod();
    const auto signature = EngineSettingsSignature(selectedMethod);
    std::wstring previousComposition;
    if (!controlled_ && (selectedMethod != inputMethod_ || signature != settingsSignature_)) {
        // Settings can change the selection while another host is composing.
        // Preserve its visible text before the loader replaces its old context.
        PVCombinedUTF16TextBuffer combined(*context_->composingText(), *context_->readingText());
        previousComposition = combined.wideComposedText();
        auto* replacement=Runtime().createOrderedContext(selectedMethod);
        if (!replacement) return result;
        replacement->activate();
        context_->deactivate(); delete context_; context_=replacement;
        inputMethod_ = selectedMethod;
        settingsSignature_ = EngineSettingsSignature(inputMethod_);
    }
    if (!event.control && !event.alt && !event.shift &&
        event.virtualKey >= VK_NUMPAD1 && event.virtualKey <= VK_NUMPAD9) {
        auto* panel = dynamic_cast<PVOneDimensionalCandidatePanel*>(context_->candidateService()->lastUsedPanel());
        std::string keys;
        if (panel) for (size_t i = 0; i < 32; ++i) {
            const auto text = panel->candidateKeyAtIndex(i).receivedString();
            if (text.size() != 1) break;
            keys += text;
        }
        const auto method = inputMethod_ == kTraditionalInputMethod ? KeypadSelectionMethod::Traditional
            : inputMethod_ == "Generic-cj-cin" ? KeypadSelectionMethod::Cangjie
            : inputMethod_ == "Generic-simplex-cin" ? KeypadSelectionMethod::Simplex
            : inputMethod_ == kSmartInputMethod ? KeypadSelectionMethod::Smart : KeypadSelectionMethod::Other;
        const int index = KeypadCandidateIndex(Runtime().keypadSelectionEnabled(), method, keys,
            event.numLock, static_cast<char>('1' + event.virtualKey - VK_NUMPAD1));
        if (index >= 0 && panel && panel->isVisible() && panel->isInControl() &&
            static_cast<size_t>(index) < panel->currentPageCandidateCount()) {
            OVKey selection(panel->candidateKeyAtIndex(index));
            Runtime().service()->resetState();
            result.handled = context_->handleKeyEvent(&selection);
            result.beep = Runtime().service()->shouldBeep();
            Snapshot(context_, result);
            result.committedText = previousComposition + result.committedText;
            return result;
        }
    }
    // Numpad text must not enter Bopomofo or candidate-selection handling.
    // Commit exactly the visible composition (including unfinished readings)
    // before the number, matching the frontend's mode-switch preservation.
    if (!event.control && !event.alt && event.virtualKey >= VK_NUMPAD0 &&
        event.virtualKey <= VK_DIVIDE) {
        if (const char character = PrintableAsciiFromVirtualKey(event)) {
            PVCombinedUTF16TextBuffer combined(*context_->composingText(), *context_->readingText());
            result.committedText = previousComposition + combined.wideComposedText() +
                                   static_cast<wchar_t>(character);
            context_->clear();
            Runtime().service()->resetState();
            result.handled = true;
            return result;
        }
    }
    PVKeyImpl keyImplementation = MakeKey(event);
    OVKey key(keyImplementation.copy());
    Runtime().service()->resetState();
    result.handled = context_->handleKeyEvent(&key);
    result.beep = Runtime().service()->shouldBeep();
    Snapshot(context_, result);
    result.committedText = previousComposition + result.committedText;
    return result;
}

bool KeyKeyEngineSession::setHostCursor(const std::wstring& text, size_t cursor) {
    if (!context_) return false;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    return static_cast<OrderedLoaderContext*>(context_)->setHostCursor(text, cursor);
}

bool KeyKeyEngineSession::prepareSuspension(EngineResult& view) {
    if (!context_ || inputMethod_!="SmartMandarin") return false;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    if (!static_cast<OrderedLoaderContext*>(context_)->prepareSuspension()) return false;
    PVCombinedUTF16TextBuffer combined(*context_->composingText(),*context_->readingText());
    view.compositionText=combined.wideComposedText();
    view.compositionCursor=static_cast<LONG>(combined.wideCursorPosition());
    return !view.compositionText.empty();
}

void KeyKeyEngineSession::reset() {
    if (!context_) return;
    std::lock_guard<std::recursive_mutex> lock(g_runtimeMutex);
    context_->clear();
    Runtime().service()->resetState();
}

}  // namespace KeyKey::WindowsTsf
