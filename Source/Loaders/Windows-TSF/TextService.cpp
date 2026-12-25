#include "TextService.h"
#include "InputModeState.h"
#include "StartupInputMode.h"
#include "TsfHost.h"
#include "SymbolTarget.h"
#include <SymbolResources.generated.h>

#include <algorithm>
#include <array>
#include <cwchar>
#include <climits>
#include <iterator>
#include <new>
#include <shellapi.h>
#include <richedit.h>
#include <utility>

#include "Diagnostics.h"
#include "FrontendSettings.h"
#include "Guids.h"
#include "LangBarButton.h"
#include "ModuleState.h"
#include "OutputConversion.h"

namespace KeyKey::WindowsTsf {
namespace {

using Microsoft::WRL::ComPtr;

constexpr UINT kPumpModeMessage = WM_APP + 71;
constexpr UINT kQuerySymbolTargetMessage = WM_APP + 72;
#ifdef KEYKEY_SYMBOL_TEST_WINDOWS
constexpr wchar_t kSymbolDispatchTitle[] = L"KeyKey test symbol dispatch v1";
#else
constexpr wchar_t kSymbolDispatchTitle[] = L"KeyKey symbol dispatch v1";
#endif
constexpr ULONG_PTR kSymbolCopyData = 0x4B535931;
constexpr DWORD kMaxSymbolBytes = 4096;
constexpr TF_PRESERVEDKEY kSymbolShortcut = {VK_OEM_COMMA, TF_MOD_CONTROL | TF_MOD_ALT};

bool IsBuiltinSymbol(const std::wstring& text) {
    for (const auto& category : BuiltinSymbolCategories())
        for (const auto& item : category.items) if (item.text==text) return true;
    return false;
}

HRESULT RangeText(ITfRange* range, TfEditCookie cookie, std::wstring& text) {
    ComPtr<ITfRange> reader;
    if (!range) return E_INVALIDARG;
    auto result = range->Clone(&reader);
    if (FAILED(result)) return result;
    text.clear();
    wchar_t buffer[1024];
    for (;;) {
        ULONG count = 0;
        result = reader->GetText(cookie, TF_TF_MOVESTART, buffer,
                                 static_cast<ULONG>(std::size(buffer)), &count);
        if (FAILED(result)) { text.clear(); return result; }
        if (count > std::size(buffer) || count > 65536 - text.size()) {
            text.clear(); return E_FAIL;
        }
        if (!count) return S_OK;
        text.append(buffer, count);
    }
}

class TerminateEditSession final : public ITfEditSession {
public:
    explicit TerminateEditSession(ITfComposition* composition, bool simplified)
        : composition_(composition), simplified_(simplified) {}
    STDMETHODIMP QueryInterface(REFIID iid, void** object) override {
        if (!object) return E_INVALIDARG;
        *object = nullptr;
        if (iid == IID_IUnknown || iid == IID_ITfEditSession) {
            *object = static_cast<ITfEditSession*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override {
        const ULONG remaining = --references_;
        if (!remaining) delete this;
        return remaining;
    }
    STDMETHODIMP DoEditSession(TfEditCookie editCookie) override {
        if (!composition_) return S_OK;
        ComPtr<ITfRange> range;
        auto result = composition_->GetRange(&range);
        if (FAILED(result)) return result;
        std::wstring text;
        result = RangeText(range.Get(), editCookie, text);
        if (FAILED(result)) return result;
        text = ConvertOutput(text, simplified_);
        if (!text.empty()) result = range->SetText(editCookie, 0, text.data(), static_cast<LONG>(text.size()));
        if (FAILED(result)) return result;
        return composition_->EndComposition(editCookie);
    }

private:
    ~TerminateEditSession() = default;
    std::atomic<ULONG> references_{1};
    ComPtr<ITfComposition> composition_;
    bool simplified_;
};

class CandidateLayoutEditSession final : public ITfEditSession {
public:
    CandidateLayoutEditSession(TextService* service, ITfContext* context,
                               unsigned long long generation)
        : service_(service), context_(context), generation_(generation) { service_->AddRef(); }
    STDMETHODIMP QueryInterface(REFIID iid, void** object) override {
        if (!object) return E_INVALIDARG;
        *object = nullptr;
        if (iid != IID_IUnknown && iid != IID_ITfEditSession) return E_NOINTERFACE;
        *object = static_cast<ITfEditSession*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override {
        const auto left = --references_; if (!left) delete this; return left;
    }
    STDMETHODIMP DoEditSession(TfEditCookie cookie) override {
        executed_=true;
        return service_->refreshCandidateLayout(cookie, context_.Get(), generation_);
    }
private:
    ~CandidateLayoutEditSession() {
        if (!executed_) service_->cancelCandidateLayout(context_.Get(),generation_);
        service_->Release();
    }
    std::atomic<ULONG> references_{1};
    TextService* service_;
    ComPtr<ITfContext> context_;
    unsigned long long generation_;
    bool executed_=false;
};

class CompositionDisplayAttributeInfo final : public ITfDisplayAttributeInfo {
public:
    CompositionDisplayAttributeInfo() { ++g_objectCount; }
    STDMETHODIMP QueryInterface(REFIID iid, void** object) override {
        if (!object) return E_INVALIDARG;
        *object = nullptr;
        if (iid == IID_IUnknown || iid == IID_ITfDisplayAttributeInfo) {
            *object = static_cast<ITfDisplayAttributeInfo*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override {
        const ULONG remaining = --references_;
        if (!remaining) delete this;
        return remaining;
    }
    STDMETHODIMP GetGUID(GUID* guid) override {
        if (!guid) return E_INVALIDARG;
        *guid = kCompositionDisplayAttributeGuid;
        return S_OK;
    }
    STDMETHODIMP GetDescription(BSTR* description) override {
        if (!description) return E_INVALIDARG;
        *description = SysAllocString(L"琦琦輸入法組字");
        return *description ? S_OK : E_OUTOFMEMORY;
    }
    STDMETHODIMP GetAttributeInfo(TF_DISPLAYATTRIBUTE* attribute) override {
        if (!attribute) return E_INVALIDARG;
        *attribute = {};
        attribute->crText.type = TF_CT_NONE;
        attribute->crBk.type = TF_CT_NONE;
        attribute->lsStyle = TF_LS_SOLID;
        attribute->crLine.type = TF_CT_NONE;
        attribute->bAttr = TF_ATTR_INPUT;
        return S_OK;
    }
    STDMETHODIMP SetAttributeInfo(const TF_DISPLAYATTRIBUTE*) override {
        return E_NOTIMPL;
    }
    STDMETHODIMP Reset() override { return S_OK; }

private:
    ~CompositionDisplayAttributeInfo() { --g_objectCount; }
    std::atomic<ULONG> references_{1};
};

class CompositionDisplayAttributeEnum final : public IEnumTfDisplayAttributeInfo {
public:
    explicit CompositionDisplayAttributeEnum(bool consumed = false)
        : consumed_(consumed) { ++g_objectCount; }
    STDMETHODIMP QueryInterface(REFIID iid, void** object) override {
        if (!object) return E_INVALIDARG;
        *object = nullptr;
        if (iid == IID_IUnknown || iid == IID_IEnumTfDisplayAttributeInfo) {
            *object = static_cast<IEnumTfDisplayAttributeInfo*>(this);
            AddRef();
            return S_OK;
        }
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override {
        const ULONG remaining = --references_;
        if (!remaining) delete this;
        return remaining;
    }
    STDMETHODIMP Clone(IEnumTfDisplayAttributeInfo** result) override {
        if (!result) return E_INVALIDARG;
        *result = new (std::nothrow) CompositionDisplayAttributeEnum(consumed_);
        return *result ? S_OK : E_OUTOFMEMORY;
    }
    STDMETHODIMP Next(ULONG count, ITfDisplayAttributeInfo** items,
                      ULONG* fetched) override {
        if (!items || (!fetched && count != 1)) return E_INVALIDARG;
        if (fetched) *fetched = 0;
        if (!count) return S_OK;
        if (consumed_) return S_FALSE;
        items[0] = new (std::nothrow) CompositionDisplayAttributeInfo();
        if (!items[0]) return E_OUTOFMEMORY;
        consumed_ = true;
        if (fetched) *fetched = 1;
        return count == 1 ? S_OK : S_FALSE;
    }
    STDMETHODIMP Reset() override { consumed_ = false; return S_OK; }
    STDMETHODIMP Skip(ULONG count) override {
        if (!count) return S_OK;
        if (consumed_) return S_FALSE;
        consumed_ = true;
        return count == 1 ? S_OK : S_FALSE;
    }

private:
    ~CompositionDisplayAttributeEnum() { --g_objectCount; }
    std::atomic<ULONG> references_{1};
    bool consumed_ = false;
};

bool IsKeyDown(UINT virtualKey) {
    return (GetKeyState(static_cast<int>(virtualKey)) & 0x8000) != 0;
}

bool IsShiftKey(UINT virtualKey) {
    return virtualKey == VK_SHIFT || virtualKey == VK_LSHIFT ||
           virtualKey == VK_RSHIFT;
}

UINT ShiftSide(UINT key, LPARAM flags) {
    if (key != VK_SHIFT) return key;
    return ((static_cast<ULONG_PTR>(flags) >> 16) & 0xff) == 0x36 ? VK_RSHIFT : VK_LSHIFT;
}

bool ShiftChord(UINT side) {
    return IsKeyDown(VK_CONTROL) || IsKeyDown(VK_MENU) ||
        IsKeyDown(VK_LWIN) || IsKeyDown(VK_RWIN) ||
        IsKeyDown(side == VK_LSHIFT ? VK_RSHIFT : VK_LSHIFT);
}

bool IsHostEditingKey(UINT virtualKey) {
    switch (virtualKey) {
        case VK_BACK:
        case VK_DELETE:
        case VK_RETURN:
        case VK_TAB:
        case VK_ESCAPE:
        case VK_LEFT:
        case VK_RIGHT:
        case VK_UP:
        case VK_DOWN:
        case VK_HOME:
        case VK_END:
        case VK_PRIOR:
        case VK_NEXT:
            return true;
        default:
            return false;
    }
}

wchar_t PrintableCharacter(const KeyEvent& event) {
    if (event.text.size() == 1 && event.text.front() >= L' ' &&
        event.text.front() <= L'~') {
        return event.text.front();
    }
    if (event.virtualKey >= 'A' && event.virtualKey <= 'Z') {
        const bool uppercase = event.shift != event.capsLock;
        return static_cast<wchar_t>((uppercase ? L'A' : L'a') +
                                    event.virtualKey - 'A');
    }
    if (event.virtualKey >= '0' && event.virtualKey <= '9') {
        static constexpr wchar_t shiftedDigits[] = L")!@#$%^&*(";
        return event.shift ? shiftedDigits[event.virtualKey - '0']
                           : static_cast<wchar_t>(event.virtualKey);
    }
    switch (event.virtualKey) {
        case VK_SPACE: return L' ';
        case VK_OEM_1: return event.shift ? L':' : L';';
        case VK_OEM_PLUS: return event.shift ? L'+' : L'=';
        case VK_OEM_COMMA: return event.shift ? L'<' : L',';
        case VK_OEM_MINUS: return event.shift ? L'_' : L'-';
        case VK_OEM_PERIOD: return event.shift ? L'>' : L'.';
        case VK_OEM_2: return event.shift ? L'?' : L'/';
        case VK_OEM_3: return event.shift ? L'~' : L'`';
        case VK_OEM_4: return event.shift ? L'{' : L'[';
        case VK_OEM_5: return event.shift ? L'|' : L'\\';
        case VK_OEM_6: return event.shift ? L'}' : L']';
        case VK_OEM_7: return event.shift ? L'"' : L'\'';
        default: return 0;
    }
}

std::wstring ToFullWidth(std::wstring text) {
    for (wchar_t& character : text) {
        if (character == L' ') {
            character = L'　';
        } else if (character >= L'!' && character <= L'~') {
            character = static_cast<wchar_t>(character - L'!' + L'！');
        }
    }
    return text;
}

const wchar_t* BuildArchitecture() {
#if defined(_M_IX86)
    return L"x86";
#elif defined(_M_X64)
    return L"x64";
#elif defined(_M_ARM64)
    return L"arm64";
#else
    return L"unknown";
#endif
}

std::wstring CurrentProcessName() {
    wchar_t path[MAX_PATH]{};
    const DWORD length = GetModuleFileNameW(nullptr, path,
                                            static_cast<DWORD>(std::size(path)));
    if (!length || length >= std::size(path)) return L"unknown";
    const wchar_t* name = wcsrchr(path, L'\\');
    return name ? name + 1 : path;
}

}  // namespace

struct TextService::InputOperation {
    enum class Kind { Key, Mode, Commit, Symbol };
    Kind kind=Kind::Key;
    ModeChange change=ModeChange::Chinese;
    ComPtr<ITfContext> context;
    KeyEvent event;
    std::string method;
    std::string settingsSignature;
    std::wstring text;
    unsigned long symbolGeneration=0;
    unsigned long long token=0,generation=0;
    bool enabled=false,fullWidth=false,fromConversion=false,handled=false,completed=false,accepted=false,ordered=false,processed=false;
    HRESULT result=E_PENDING;
};

struct TextService::SuspendedInput {
    ComPtr<ITfContext> context;
    ComPtr<ITfRange> range,selection;
    std::unique_ptr<KeyKeyEngineSession> engine;
    EngineResult view;
    HWND owner=nullptr;
    HANDLE ownerToken=nullptr;
    LONG nativeStart=0,nativeCaret=0;
    bool away=false,fullWidth=false,simplified=false;
    std::string method,settings;
};

namespace {
bool NativeReadingOwner(HWND window) {
    DWORD process=0;
    if (!window || GetWindowThreadProcessId(window,&process)!=GetCurrentThreadId() || process!=GetCurrentProcessId()) return false;
    wchar_t name[64]{}; GetClassNameW(window,name,static_cast<int>(std::size(name)));
    return _wcsicmp(name,L"Edit")==0 || _wcsnicmp(name,L"RichEdit",8)==0;
}
bool NativeSelection(HWND window,LONG& start,LONG& end) {
    if (!NativeReadingOwner(window)) return false;
    DWORD first=0,last=0;
    SendMessageW(window,EM_GETSEL,reinterpret_cast<WPARAM>(&first),reinterpret_cast<LPARAM>(&last));
    if (first>LONG_MAX || last>LONG_MAX) return false;
    start=static_cast<LONG>(first); end=static_cast<LONG>(last); return true;
}
bool NativeReadingText(HWND window,LONG start,const std::wstring& expected) {
    if (!NativeReadingOwner(window) || start<0 || expected.empty()) return false;
    wchar_t name[64]{}; GetClassNameW(window,name,static_cast<int>(std::size(name)));
    if (_wcsicmp(name,L"Edit")==0) return false; // No range-read contract on plain EDIT.
    std::wstring text(expected.size()+1,L'\0');
    TEXTRANGEW range{{start,start+static_cast<LONG>(expected.size())},text.data()};
    const auto count=SendMessageW(window,EM_GETTEXTRANGE,0,reinterpret_cast<LPARAM>(&range));
    return count==static_cast<LRESULT>(expected.size()) && text.compare(0,expected.size(),expected)==0;
}
}

void TextService::clearSuspendedInput() {
    suspendedInput_.clear();
    for (const auto& [owner,token] : resumeOwners_)
        if (IsWindow(owner) && GetPropW(owner,resumePropertyName_.c_str())==token)
            RemovePropW(owner,resumePropertyName_.c_str());
    resumeOwners_.clear();
}

void TextService::observeSuspendedFocus(ITfContext* context) {
    for (auto& saved : suspendedInput_)
        if (!context || (saved->owner ? GetFocus()!=saved->owner : context!=saved->context.Get())) saved->away=true;
}

bool TextService::hasSuspendedInput() const {
    return std::any_of(suspendedInput_.begin(),suspendedInput_.end(),[&](const auto& saved) {
        return saved->away && (saved->owner ? GetFocus()==saved->owner &&
            GetPropW(saved->owner,resumePropertyName_.c_str())==saved->ownerToken :
            textEditContext_.Get()==saved->context.Get());
    });
}

void TextService::suspendComposition(bool away) {
    // Retain engine state, never a pending key/effect. Interrupted writes still
    // use the cancellation path rather than being replayed after focus returns.
    if (!composition_ || !engine_ || editingInput_ || !inputQueue_.empty() || retainedInputResult_) return;
    const auto generation=inputGeneration_;
    const auto composition=composition_;
    const auto context=compositionContext_;
    const auto owner=compositionOwner_;
    const auto ownerToken=compositionOwnerToken_;
    EngineResult view;
    if (!engine_->prepareSuspension(view) || view.compositionText!=compositionHostText_) return;
    auto saved=std::make_unique<SuspendedInput>();
    saved->context=context; saved->view=std::move(view);
    saved->selection=compositionHostSelection_; saved->away=away || !uiThreadFocused_;
    saved->method=effectiveInputMethod_; saved->settings=effectiveSettingsSignature_;
    saved->fullWidth=fullWidthMode_; saved->simplified=compositionSimplifiedOutput_;
    TF_STATUS status{};
    const bool transitory=SUCCEEDED(context->GetStatus(&status)) && (status.dwStaticFlags&TF_SS_TRANSITORY);
    if (generation!=inputGeneration_ || composition_!=composition) return;
    if (transitory) {
        LONG first=0,last=0;
        if (!owner || !NativeSelection(owner,first,last) || first!=last) return;
        const LONG start=first-saved->view.compositionCursor;
        if (!NativeReadingText(owner,start,saved->view.compositionText)) return;
        saved->owner=owner; saved->ownerToken=ownerToken;
        saved->nativeStart=start; saved->nativeCaret=first;
    } else {
        if (FAILED(composition->GetRange(&saved->range)) || !saved->range || !saved->selection) return;
    }
    if (generation!=inputGeneration_ || composition_!=composition) return;
    auto replacement=KeyKeyEngineSession::CreateControlled(effectiveInputMethod_);
    if (!replacement || !replacement->ready() || generation!=inputGeneration_ || composition_!=composition) return;
    saved->engine=std::move(engine_); engine_=std::move(replacement);
    suspendedInput_.erase(std::remove_if(suspendedInput_.begin(),suspendedInput_.end(),[&](const auto& old) {
        return saved->owner ? old->owner==saved->owner : old->context==saved->context;
    }),suspendedInput_.end());
    if (suspendedInput_.size()>=8) suspendedInput_.erase(suspendedInput_.begin());
    suspendedInput_.push_back(std::move(saved));
    Trace("Suspended unfinished reading for original host");
}

HRESULT TextService::restoreSuspendedInput(TfEditCookie cookie,ITfContext* context) {
    if (composition_ || retainedInputResult_ || !chineseMode_) return S_OK;
    for (auto it=suspendedInput_.begin();it!=suspendedInput_.end();) {
        const auto& candidate=**it;
        if (candidate.owner && (!IsWindow(candidate.owner) || GetPropW(candidate.owner,resumePropertyName_.c_str())!=candidate.ownerToken)) {
            it=suspendedInput_.erase(it); continue;
        }
        const bool target=candidate.owner ? GetFocus()==candidate.owner : candidate.context.Get()==context;
        if (!target) { ++it; continue; }
        // Even a selection/text query can reenter Deactivate. Own the snapshot
        // before the first host call, not only before starting a composition.
        auto held=std::move(*it);
        suspendedInput_.erase(it);
        auto& saved=*held;
        const auto generation=inputGeneration_;
        bool valid=saved.away && saved.context.Get()==context && saved.method==effectiveInputMethod_ &&
            saved.settings==effectiveSettingsSignature_ && saved.fullWidth==fullWidthMode_ && saved.simplified==simplifiedOutput_;
        if (saved.owner) {
            LONG first=0,last=0;
            valid=valid && NativeSelection(saved.owner,first,last) && first==last && first==saved.nativeCaret &&
                NativeReadingText(saved.owner,saved.nativeStart,saved.view.compositionText);
        } else if (valid) {
            std::wstring text; TF_SELECTION selection{}; ULONG fetched=0;
            auto status=context->GetSelection(cookie,TF_DEFAULT_SELECTION,1,&selection,&fetched);
            ComPtr<ITfRange> selected; selected.Attach(selection.range); LONG start=1,end=1;
            if (generation!=inputGeneration_) return E_ABORT;
            valid=isFocusedContext(context) && SUCCEEDED(status) && fetched && selected &&
                SUCCEEDED(RangeText(saved.range.Get(),cookie,text)) && text==saved.view.compositionText &&
                SUCCEEDED(selected->CompareStart(cookie,saved.selection.Get(),TF_ANCHOR_START,&start)) && start==0 &&
                SUCCEEDED(selected->CompareEnd(cookie,saved.selection.Get(),TF_ANCHOR_END,&end)) && end==0;
        }
        if (generation!=inputGeneration_) return E_ABORT;
        if (!valid) return S_OK;
        HRESULT status=S_OK;
        if (saved.owner) {
            // Only the verified original editor receives this selection. TSF's
            // IMM bridge then replaces that text through its normal pipeline.
            if (GetFocus()!=saved.owner || GetPropW(saved.owner,resumePropertyName_.c_str())!=saved.ownerToken) return E_ABORT;
            SendMessageW(saved.owner,EM_SETSEL,saved.nativeStart,saved.nativeStart+saved.view.compositionText.size());
            if (generation!=inputGeneration_ || GetFocus()!=saved.owner ||
                GetPropW(saved.owner,resumePropertyName_.c_str())!=saved.ownerToken) return E_ABORT;
            status=ensureComposition(cookie,context);
            if (generation==inputGeneration_ && SUCCEEDED(status) && GetFocus()!=saved.owner) {
                endComposition(cookie,false); return E_ABORT;
            }
            if (FAILED(status) && generation==inputGeneration_ && GetFocus()==saved.owner)
                SendMessageW(saved.owner,EM_SETSEL,saved.nativeCaret,saved.nativeCaret);
        } else {
            ComPtr<ITfContextComposition> owner;
            ComPtr<ITfComposition> resumed;
            status=context->QueryInterface(IID_PPV_ARGS(&owner));
            if (SUCCEEDED(status)) status=owner->StartComposition(cookie,saved.range.Get(),this,&resumed);
            if (generation!=inputGeneration_) { if (resumed) resumed->EndComposition(cookie); return E_ABORT; }
            if (SUCCEEDED(status) && !resumed) status=E_ACCESSDENIED;
            if (SUCCEEDED(status)) { composition_=resumed; compositionContext_=context; }
        }
        if (generation!=inputGeneration_) return E_ABORT;
        if (FAILED(status)) { suspendedInput_.push_back(std::move(held)); return status; }
        engine_=std::move(saved.engine); compositionSimplifiedOutput_=saved.simplified;
        compositionHostSelection_.Reset(); compositionHostText_.clear();
        Trace("Resumed unfinished reading in verified original host");
        return S_OK;
    }
    return S_OK;
}

class TextService::InputEditSession final : public ITfEditSession {
public:
    InputEditSession(TextService* service,std::shared_ptr<InputOperation> operation)
        : service_(service),operation_(std::move(operation)) { service_->AddRef(); }
    STDMETHODIMP QueryInterface(REFIID iid,void** object) override {
        if (!object) return E_POINTER; *object=nullptr;
        if (iid!=IID_IUnknown && iid!=IID_ITfEditSession) return E_NOINTERFACE;
        *object=static_cast<ITfEditSession*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override {
        const auto left=--references_; if (!left) delete this; return left;
    }
    STDMETHODIMP DoEditSession(TfEditCookie cookie) override {
        if (executed_) return result_;
        executed_=true;
        service_->editingInput_=true;
        result_=service_->runInput(cookie,operation_);
        service_->editingInput_=false;
        service_->completeInput(operation_,result_,false);
        return result_;
    }
private:
    ~InputEditSession() {
        if (!executed_) service_->completeInput(operation_,E_ABORT,true);
        service_->Release();
    }
    std::atomic<ULONG> references_{1};
    TextService* service_;
    std::shared_ptr<InputOperation> operation_;
    bool executed_=false;
    HRESULT result_=S_FALSE;
};

ComPtr<ITfContext> TextService::inputContext() const {
    if (!inputQueue_.empty()) return inputQueue_.back()->context;
    if (compositionContext_) return compositionContext_;
    ComPtr<ITfDocumentMgr> document; ComPtr<ITfContext> context;
    if (threadManager_ && SUCCEEDED(threadManager_->GetFocus(&document)) && document)
        document->GetTop(&context);
    return context ? context : textEditContext_;
}
bool TextService::projectedChineseMode() const {
    bool value=chineseMode_;
    for (const auto& op : inputQueue_) if (op->kind==InputOperation::Kind::Mode) {
        if (op->change==ModeChange::Chinese || op->change==ModeChange::Host) value=op->enabled;
        if (op->change==ModeChange::Method) value=op->enabled;
    }
    return value;
}
bool TextService::projectedWidthMode() const {
    bool value=fullWidthMode_;
    for (const auto& op : inputQueue_) if (op->kind==InputOperation::Kind::Mode) {
        if (op->change==ModeChange::Width) value=op->enabled;
        if (op->change==ModeChange::Host) value=op->fullWidth;
    }
    return value;
}
bool TextService::orderedPrintableKey(const KeyEvent& event) const {
    return !event.control && !event.alt && PrintableCharacter(event)!=0;
}
void TextService::cancelInput(bool resyncHost) {
    // Text operations belong to their original context; host modes belong to
    // this thread. Discard the operations but reread live modes after cleanup.
    const bool lostHostMode=restoreHostMode_ || std::any_of(inputQueue_.begin(),inputQueue_.end(),[](const auto& op) {
        return op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Host;
    });
    ++inputGeneration_;
    for (auto& op : inputQueue_) { op->completed=true; op->result=E_ABORT; }
    inputQueue_.clear(); activeInput_.reset(); pendingModeCommit_=false; blockedInput_=false;
    retainedInputResult_.reset(); retainedInputContext_.Reset(); retainedCommitWritten_=false;
    retainedCommitRange_.Reset(); retainedCommitCaretSet_=false; retainedCommitNeedsEnd_=false;
    restoreHostMode_=false;
    resyncHostMode_=resyncHost && (resyncHostMode_ || lostHostMode);
    if (!resyncHost || resyncHostMode_) modeRecoveryPending_=false;
    if (resyncHostMode_) postModePump();
    if (inputLease_) { inputLease_=false; EndOrderedEngineInput(); }
}
void TextService::completeInput(const std::shared_ptr<InputOperation>& op,HRESULT result,bool cancelled) {
    if (op->completed || op->generation!=inputGeneration_ || activeInput_!=op) return;
    if (!cancelled && FAILED(result) && op->kind==InputOperation::Kind::Key && (op->accepted || op->ordered)) {
        // An already accepted key is retained in this original context. Retry
        // only on a subsequent input request; never rerun a processed engine key.
        op->result=result; activeInput_.reset(); blockedInput_=true; return;
    }
    if (!cancelled && FAILED(result) && op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Host) {
        // The host may deny a write session before DoEditSession is called.
        // Reconcile to our retained composition/mode outside its notification.
        restoreHostMode_=true; postModePump();
    }
    op->completed=true; op->result=result;
    if (cancelled) {
        // TSF may cancel without DoEditSession. Do not retain a service-wide
        // pending latch or replay accepted input into a future context.
        cancelInput();
        if (resyncHostMode_) abandonComposition();
        return;
    }
    activeInput_.reset();
    if (!inputQueue_.empty() && inputQueue_.front()==op) inputQueue_.pop_front();
    pendingModeCommit_=std::any_of(inputQueue_.begin(),inputQueue_.end(),[](const auto& item) {
        return item->kind!=InputOperation::Kind::Key;
    });
    if (inputQueue_.empty() && inputLease_) { inputLease_=false; EndOrderedEngineInput(); }
    if (!pumpingInput_) pumpInput();
}
void TextService::pumpInput() {
    if (pumpingInput_ || activeInput_ || blockedInput_) return;
    pumpingInput_=true;
    if (resyncHostMode_ && !inModeNotification_ && !composition_ && !retainedInputResult_)
        resyncCancelledHostMode();
    if (modeRecoveryPending_ && !inModeNotification_) retryModeRecovery();
    if (restoreHostMode_ && !inModeNotification_) {
        restoreHostMode_=false;
        const auto chinese=publishChineseMode(chineseMode_);
        const auto width=setFullWidthMode(fullWidthMode_);
        if (FAILED(chinese) || FAILED(width)) Trace("Host mode restore failed chinese=0x%08lX width=0x%08lX",
            static_cast<unsigned long>(chinese),static_cast<unsigned long>(width));
    }
    while (!activeInput_ && !blockedInput_ && !inputQueue_.empty()) {
        auto op=inputQueue_.front();
        // A host can change mode before there is a text store. Posting to our
        // UI thread also handles that case without any write inside OnChange.
        if (!op->context && inModeNotification_ && postModePump()) break;
        activeInput_=op;
        if (!op->context) {
            const auto result=runInput(0,op); completeInput(op,result,false); continue;
        }
        auto* session=new (std::nothrow) InputEditSession(this,op);
        if (!session) { completeInput(op,E_OUTOFMEMORY,false); continue; }
        HRESULT edited=E_FAIL;
        const bool defer = inModeNotification_ || op->kind==InputOperation::Kind::Symbol ||
            (op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Host);
        auto requested=op->context->RequestEditSession(clientId_,session,
            (defer ? TF_ES_ASYNC : TF_ES_SYNC)|TF_ES_READWRITE,&edited);
        if (!defer && !op->completed && (requested==TF_E_SYNCHRONOUS || requested==TF_E_LOCKED ||
            (SUCCEEDED(requested) && (edited==TF_E_SYNCHRONOUS || edited==TF_E_LOCKED)))) {
            edited=E_FAIL;
            requested=op->context->RequestEditSession(clientId_,session,TF_ES_ASYNCDONTCARE|TF_ES_READWRITE,&edited);
        }
        if (!op->completed && SUCCEEDED(requested) && SUCCEEDED(edited)) op->accepted=true;
        else if (!op->completed) completeInput(op,FAILED(requested)?requested:edited,false);
        session->Release();
    }
    pumpingInput_=false;
}
bool TextService::enqueueInput(const std::shared_ptr<InputOperation>& op) {
    // A no-context host mode can be posted just before the first field/key
    // appears. Adopt it before changing contexts rather than canceling it.
    if (op->context && !inputQueue_.empty() && !inputQueue_.front()->context &&
        !inModeNotification_) pumpInput();
    if (op->context && ((!inputQueue_.empty() && inputQueue_.front()->context.Get()!=op->context.Get()) ||
        (retainedInputContext_ && retainedInputContext_.Get()!=op->context.Get()))) {
        cancelInput(); abandonComposition();
        // The first operation in a new field must see the live host mode,
        // even if the posted resynchronization has not run yet.
        if (resyncHostMode_ && !inModeNotification_) pumpInput();
    }
    op->token=++nextInputToken_; op->generation=inputGeneration_;
    op->ordered=!inputQueue_.empty();
    if (!inputLease_) { BeginOrderedEngineInput(); inputLease_=true; }
    inputQueue_.push_back(op);
    blockedInput_=false;
    if (op->kind!=InputOperation::Kind::Key) pendingModeCommit_=true;
    pumpInput();
    return op->completed ? (op->kind==InputOperation::Kind::Key ? op->handled : SUCCEEDED(op->result))
                         : (op->accepted || op->ordered);
}
bool TextService::requestModeChange(ModeChange change,bool enabled,const std::string& method) {
    auto op=std::make_shared<InputOperation>(); op->kind=InputOperation::Kind::Mode;
    op->change=change; op->enabled=enabled; op->method=method; op->context=inputContext();
    if (change==ModeChange::Method) op->settingsSignature=EngineSettingsSignature(method);
    return enqueueInput(op);
}
bool TextService::requestKey(ITfContext* context,const KeyEvent& event) {
    if ((resyncHostMode_ || modeRecoveryPending_ || restoreHostMode_) && !inModeNotification_) pumpInput();
    if (!IsInputContextEnabled(context) || !isPotentialKey(event)) return false;
    auto op=std::make_shared<InputOperation>(); op->context=context; op->event=event;
    return enqueueInput(op);
}
bool TextService::requestSymbol(ITfContext* context,const std::wstring& text,unsigned long generation) {
    auto op=std::make_shared<InputOperation>(); op->kind=InputOperation::Kind::Symbol;
    op->context=context; op->text=text; op->symbolGeneration=generation;
    return enqueueInput(op);
}
HRESULT TextService::runInput(TfEditCookie cookie,const std::shared_ptr<InputOperation>& op) {
    if (op->completed || op->generation!=inputGeneration_ || activeInput_!=op) return S_FALSE;
    auto* context=op->context.Get();
    if (context && !IsInputContextEnabled(context) && op->kind!=InputOperation::Kind::Mode) {
        completeInput(op,E_ABORT,true);
        return S_FALSE;
    }
    if (context) {
        if (op->kind==InputOperation::Kind::Key && !op->processed) {
            const auto restored=restoreSuspendedInput(cookie,context);
            if (op->completed || op->generation!=inputGeneration_ || activeInput_!=op) return S_FALSE;
            if (FAILED(restored)) return restored;
        }
        const auto selection = reconcileHostSelection(cookie,context);
        if (op->completed || op->generation!=inputGeneration_ || activeInput_!=op) return S_FALSE;
        if (FAILED(selection)) return selection;
        const auto result=retryInputResult(cookie,context);
        if (op->completed || op->generation!=inputGeneration_ || activeInput_!=op) return S_FALSE;
        if (FAILED(result)) return result;
    }
    if (op->kind==InputOperation::Kind::Key) {
        const auto result=op->processed ? S_OK : processKey(cookie,context,op->event,&op->handled,&op->processed);
        if (op->processed && op->handled) return result;
        // A printable key accepted while an earlier edit was pending cannot
        // later be returned to TSF. Preserve the engine's pass-through result
        // by inserting the same character in this operation's original context.
        if (SUCCEEDED(result) && !op->handled && (op->ordered || op->accepted) &&
            !op->event.control && !op->event.alt && PrintableCharacter(op->event)) {
            auto status=commitCompositionForModeSwitch(cookie,context);
            if (FAILED(status)) return status;
            auto text=std::wstring(1,PrintableCharacter(op->event));
            if (fullWidthMode_) text=ToFullWidth(std::move(text));
            retainedInputResult_=std::make_unique<EngineResult>(); retainedInputResult_->committedText=text;
            retainedInputContext_=context; retainedCommitWritten_=false;
            op->processed=true; op->handled=true;
            return retryInputResult(cookie,context);
        }
        return result;
    }
    if (op->kind==InputOperation::Kind::Symbol)
        return insertSymbol(cookie,context,op->text,op->symbolGeneration);
    std::unique_ptr<KeyKeyEngineSession> prepared;
    if (op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Method) {
        prepared=KeyKeyEngineSession::CreateControlled(op->method);
        if (!prepared || !prepared->ready()) return E_FAIL;
    }
    const auto committed=commitCompositionForModeSwitch(cookie,context);
    if (FAILED(committed)) {
        if (op->kind==InputOperation::Kind::Mode &&
            (op->change==ModeChange::Chinese || op->change==ModeChange::Width)) {
            publishChineseMode(chineseMode_); setFullWidthMode(fullWidthMode_);
        }
        return committed;
    }
    if (op->kind==InputOperation::Kind::Commit) return S_OK;
    if (op->change!=ModeChange::Host || op->enabled!=chineseMode_ || op->fullWidth!=fullWidthMode_)
        clearSuspendedInput();
    invalidateSymbolTarget();
    switch (op->change) {
        case ModeChange::Chinese: return publishChineseMode(op->enabled);
        case ModeChange::Width: return setFullWidthMode(op->enabled);
        case ModeChange::Host:
            // The host already published this state. Never echo its notification.
            chineseMode_=op->enabled; fullWidthMode_=op->fullWidth;
            resetShiftGesture(); refreshLangBar();
            return inModeNotification_ ? S_OK : reconcileHostMode(op->enabled,op->fromConversion);
        case ModeChange::Method: {
            // Keep the old engine and effective state until all publication
            // steps succeed. A failed TSF write must not persist a new method.
            const auto previousMethod=ObservedInputMethod();
            const bool previousChinese=chineseMode_;
            const auto restoreMode=[&] {
                const auto restored=publishChineseMode(previousChinese);
                if (FAILED(restored)) {
                    chineseMode_=previousChinese; refreshLangBar();
                    scheduleModeRecovery(previousChinese,fullWidthMode_);
                    Trace("Method switch mode rollback failed hr=0x%08lX",static_cast<unsigned long>(restored));
                }
            };
            const auto restoreSelection=[&] {
                if (!SelectInputMethod(previousMethod.c_str())) Trace("Method switch preference rollback failed");
                restoreMode();
            };
            auto result=publishChineseMode(op->enabled);
            if (FAILED(result)) return result;
            if (!SelectInputMethod(op->method.c_str())) { restoreSelection(); return E_FAIL; }
            result=threadManager_ ? sharedInputMethod_.write(clientId_,op->method.c_str()) : S_OK;
            if (FAILED(result)) {
                restoreSelection();
                return result;
            }
            engine_=std::move(prepared); effectiveInputMethod_=op->method;
            effectiveSettingsSignature_=EngineSettingsSignature(op->method); lastLocalInputMethod_=op->method;
            refreshLangBar();
            return S_OK;
        }
        case ModeChange::Simplified:
            if (FAILED(sharedOutputState_.write(clientId_,op->enabled)) && !SaveSimplifiedOutputPreference(op->enabled)) return E_FAIL;
            SaveSimplifiedOutputPreference(op->enabled);
            simplifiedOutput_=op->enabled; lastLocalSimplifiedOutput_=op->enabled; outputSettingsInitialized_=true;
            refreshLangBar(); break;
    }
    return S_OK;
}

TextService::TextService() = default;
TextService::~TextService() {
    clearSuspendedInput();
    closeSymbols();
    if (symbolDispatchWindow_) DestroyWindow(symbolDispatchWindow_);
    if (modeWindow_) DestroyWindow(modeWindow_);
}

bool TextService::ensureSymbolDispatch() {
    if (symbolDispatchWindow_) return true;
    // A hidden, independent owner keeps the palette visible when an editor
    // loses focus or is minimized. Subclass STATIC to allow clean DLL unload.
    symbolDispatchWindow_=CreateWindowExW(WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW,
        L"STATIC",kSymbolDispatchTitle,WS_POPUP,0,0,0,0,nullptr,nullptr,g_module,nullptr);
    if (!symbolDispatchWindow_) return false;
    SetWindowLongPtrW(symbolDispatchWindow_,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(this));
    symbolDispatchOriginalProc_=reinterpret_cast<WNDPROC>(SetWindowLongPtrW(
        symbolDispatchWindow_,GWLP_WNDPROC,reinterpret_cast<LONG_PTR>(SymbolDispatchProc)));
    if (!symbolDispatchOriginalProc_) { DestroyWindow(symbolDispatchWindow_); return false; }
    return true;
}

LRESULT CALLBACK TextService::SymbolDispatchProc(HWND window,UINT message,WPARAM wp,LPARAM lp) {
    auto* service=reinterpret_cast<TextService*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    const auto original=service ? service->symbolDispatchOriginalProc_ : nullptr;
    if (service && message==kQuerySymbolTargetMessage) {
        service->AddRef();
        const bool available=static_cast<bool>(service->focusedSymbolContext());
        service->Release();
        return available;
    }
    if (service && message==WM_COPYDATA) {
        const auto* data=reinterpret_cast<const COPYDATASTRUCT*>(lp);
        // WM_COPYDATA marshals bytes across x86/x64. Accept only our bounded
        // built-in symbol inventory; never accept an arbitrary text command.
        if (!data || data->dwData!=kSymbolCopyData || !data->lpData ||
            data->cbData<sizeof(wchar_t)*2 || data->cbData>kMaxSymbolBytes ||
            data->cbData%sizeof(wchar_t)) return FALSE;
        const auto* text=static_cast<const wchar_t*>(data->lpData);
        const size_t count=data->cbData/sizeof(wchar_t);
        if (text[count-1]!=L'\0' || wcsnlen(text,count)!=count-1) return FALSE;
        const std::wstring value(text,count-1);
        if (!IsBuiltinSymbol(value)) return FALSE;
        service->AddRef();
        const bool accepted=service->receiveSymbol(value);
        service->Release();
        return accepted;
    }
    if (service && message==WM_NCDESTROY) {
        service->symbolDispatchWindow_=nullptr;
        service->symbolDispatchOriginalProc_=nullptr;
        SetWindowLongPtrW(window,GWLP_USERDATA,0);
    }
    return original ? CallWindowProcW(original,window,message,wp,lp) : DefWindowProcW(window,message,wp,lp);
}

bool TextService::routeSymbol(const std::wstring& text) {
    const HWND foreground=GetForegroundWindow();
    if (!IsBuiltinSymbol(text) || (text.size()+1)*sizeof(wchar_t)>kMaxSymbolBytes) return false;
    COPYDATASTRUCT data{kSymbolCopyData,static_cast<DWORD>((text.size()+1)*sizeof(wchar_t)),
        const_cast<wchar_t*>(text.c_str())};
    for (const HWND target : SymbolTargets(foreground,kSymbolDispatchTitle)) {
        if (GetForegroundWindow()!=foreground) return false;
        DWORD_PTR accepted=FALSE;
        // Only try another service after an explicit rejection. Never retry
        // an ambiguous timeout: the target may already have queued the edit.
        if (!SendMessageTimeoutW(target,WM_COPYDATA,reinterpret_cast<WPARAM>(symbolDispatchWindow_),
            reinterpret_cast<LPARAM>(&data),SMTO_ABORTIFHUNG|SMTO_BLOCK,500,&accepted)) return false;
        if (accepted) return true;
    }
    return false;
}

bool TextService::symbolTargetAvailable() {
    const HWND foreground=GetForegroundWindow();
    const ULONGLONG deadline=GetTickCount64()+80;
    for (const HWND target : SymbolTargets(foreground,kSymbolDispatchTitle)) {
        const auto now=GetTickCount64();
        if (GetForegroundWindow()!=foreground || now>=deadline) return false;
        DWORD_PTR available=FALSE;
        if (!SendMessageTimeoutW(target,kQuerySymbolTargetMessage,0,0,SMTO_ABORTIFHUNG|SMTO_BLOCK,
            static_cast<UINT>(deadline-now),&available)) return false;
        if (available) return GetForegroundWindow()==foreground;
    }
    return false;
}

ComPtr<ITfContext> TextService::focusedSymbolContext() {
    DWORD process=0;
    const HWND foreground=GetForegroundWindow();
    GetWindowThreadProcessId(foreground,&process);
    const DWORD thread=SymbolInputThread(foreground);
    if (process!=GetCurrentProcessId() || thread!=GetCurrentThreadId() ||
        !threadManager_ || !keyEventSinkForeground_ || !uiThreadFocused_) return {};
    ComPtr<ITfDocumentMgr> document;
    ComPtr<ITfContext> context;
    if (FAILED(threadManager_->GetFocus(&document)) || !document ||
        FAILED(document->GetTop(&context)) || !isFocusedContext(context.Get()) ||
        !IsInputContextEnabled(context.Get())) return {};
    return context;
}

bool TextService::receiveSymbol(const std::wstring& text) {
    const auto context=focusedSymbolContext();
    if (!context) return false;
    if (symbolContext_.Get()!=context.Get()) {
        invalidateSymbolTarget();
        symbolContext_=context;
    }
    return requestSymbol(context.Get(),text,symbolGeneration_);
}

LRESULT CALLBACK TextService::ModeWindowProc(HWND window,UINT message,WPARAM wp,LPARAM lp) {
    auto* service=reinterpret_cast<TextService*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    const auto original=service ? service->modeOriginalProc_ : nullptr;
    if (service && message==kPumpModeMessage) {
        service->AddRef();
        service->modePumpPosted_=false; service->pumpInput();
        service->Release(); return 0;
    }
    if (message==WM_NCDESTROY && service) {
        service->modeWindow_=nullptr; service->modePumpPosted_=false;
        service->modeOriginalProc_=nullptr;
        SetWindowLongPtrW(window,GWLP_USERDATA,0);
    }
    return original ? CallWindowProcW(original,window,message,wp,lp) : DefWindowProcW(window,message,wp,lp);
}

bool TextService::postModePump() {
    if (modePumpPosted_) return true;
    if (!modeWindow_) {
        // Subclass the system class instead of leaving a DLL-owned window
        // class registered after a text service DLL unload/reload.
        modeWindow_=CreateWindowExW(0,L"STATIC",L"KeyKey mode dispatch",0,0,0,0,0,HWND_MESSAGE,nullptr,g_module,nullptr);
        if (modeWindow_) {
            SetWindowLongPtrW(modeWindow_,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(this));
            modeOriginalProc_=reinterpret_cast<WNDPROC>(SetWindowLongPtrW(modeWindow_,GWLP_WNDPROC,
                reinterpret_cast<LONG_PTR>(ModeWindowProc)));
            if (!modeOriginalProc_) { DestroyWindow(modeWindow_); modeWindow_=nullptr; }
        }
    }
    modePumpPosted_=modeWindow_ && PostMessageW(modeWindow_,kPumpModeMessage,0,0);
    if (!modePumpPosted_) Trace("Host mode dispatch failed error=%lu",GetLastError());
    return modePumpPosted_;
}

HRESULT TextService::CreateInstance(IUnknown* outer, REFIID iid, void** object) {
    if (!object) return E_INVALIDARG;
    *object = nullptr;
    if (outer) return CLASS_E_NOAGGREGATION;
    auto* service = new (std::nothrow) TextService();
    if (!service) return E_OUTOFMEMORY;
    const HRESULT result = service->QueryInterface(iid, object);
    service->Release();
    return result;
}

STDMETHODIMP TextService::QueryInterface(REFIID iid, void** object) {
    if (!object) return E_INVALIDARG;
    *object = nullptr;
    if (iid == IID_IUnknown || iid == IID_ITfTextInputProcessor ||
        iid == IID_ITfTextInputProcessorEx) {
        *object = static_cast<ITfTextInputProcessorEx*>(this);
    } else if (iid == IID_ITfKeyEventSink) {
        *object = static_cast<ITfKeyEventSink*>(this);
    } else if (iid == IID_ITfCompositionSink) {
        *object = static_cast<ITfCompositionSink*>(this);
    } else if (iid == IID_ITfTextEditSink) {
        *object = static_cast<ITfTextEditSink*>(this);
    } else if (iid == IID_ITfTextLayoutSink) {
        *object = static_cast<ITfTextLayoutSink*>(this);
    } else if (iid == IID_ITfThreadMgrEventSink) {
        *object = static_cast<ITfThreadMgrEventSink*>(this);
    } else if (iid == IID_ITfThreadFocusSink) {
        *object = static_cast<ITfThreadFocusSink*>(this);
    } else if (iid == IID_ITfCompartmentEventSink) {
        *object = static_cast<ITfCompartmentEventSink*>(this);
    } else if (iid == IID_ITfDisplayAttributeProvider) {
        *object = static_cast<ITfDisplayAttributeProvider*>(this);
    } else if (iid == IID_ITfFunctionProvider) {
        *object = static_cast<ITfFunctionProvider*>(this);
    } else if (iid == IID_ITfFnConfigure || iid == IID_ITfFunction) {
        *object = static_cast<ITfFnConfigure*>(this);
    } else {
        return E_NOINTERFACE;
    }
    AddRef();
    return S_OK;
}

STDMETHODIMP_(ULONG) TextService::AddRef() { return ++referenceCount_; }
STDMETHODIMP_(ULONG) TextService::Release() {
    const ULONG remaining = --referenceCount_;
    if (!remaining) delete this;
    return remaining;
}

STDMETHODIMP TextService::Activate(ITfThreadMgr* threadManager, TfClientId clientId) {
    return ActivateEx(threadManager, clientId, 0);
}

STDMETHODIMP TextService::ActivateEx(ITfThreadMgr* threadManager, TfClientId clientId,
                                     DWORD flags) {
    if (!threadManager || clientId == TF_CLIENTID_NULL) return E_INVALIDARG;
    if (threadManager_) return S_OK;

    threadManager_ = threadManager;
    clientId_ = clientId;
    ComPtr<ITfCategoryMgr> categoryManager;
    if (SUCCEEDED(CoCreateInstance(CLSID_TF_CategoryMgr, nullptr,
                                   CLSCTX_INPROC_SERVER,
                                   IID_PPV_ARGS(&categoryManager)))) {
        const HRESULT attributeResult = categoryManager->RegisterGUID(
            kCompositionDisplayAttributeGuid, &compositionDisplayAttributeAtom_);
        Trace("Composition display attribute hr=0x%08lX atom=%lu",
              static_cast<unsigned long>(attributeResult),
              static_cast<unsigned long>(compositionDisplayAttributeAtom_));
    }
    effectiveInputMethod_=ObservedInputMethod();
    lastLocalInputMethod_=effectiveInputMethod_;
    engine_ = KeyKeyEngineSession::CreateControlled(effectiveInputMethod_);
    effectiveSettingsSignature_=EngineSettingsSignature(effectiveInputMethod_);
    for (const auto& method : kInputMethods) {
        Trace("InputMethod available method=%s available=%d", method.identifier,
              IsInputMethodAvailable(method.identifier));
    }
    immersiveMode_ = (flags & TF_TMF_IMMERSIVEMODE) != 0;
    ComPtr<ITfThreadMgrEx> extended;
    DWORD activeFlags=0;
    if (SUCCEEDED(threadManager_.As(&extended)) && SUCCEEDED(extended->GetActiveFlags(&activeFlags)))
        immersiveMode_=(activeFlags & TF_TMF_IMMERSIVEMODE)!=0;
    uiThreadFocused_=true;
    keyEventSinkForeground_=true;
    ensureSymbolDispatch();
    const HRESULT sharedResult = sharedInputMethod_.connect(threadManager_.Get());
    sharedOutputState_.connect(threadManager_.Get());
    sharedCangjieSettings_.connect(threadManager_.Get());
    sharedSimplexSettings_.connect(threadManager_.Get(), TableSettingsGuid(true));
    sharedRuntimePreferences_.connect(threadManager_.Get());
    Trace("SharedInputMethod connect hr=0x%08lX", static_cast<unsigned long>(sharedResult));
    syncInputMethod();
    Trace("Activate process=%ls arch=%ls client=%lu flags=0x%08lX engineReady=%d",
          CurrentProcessName().c_str(), BuildArchitecture(),
          static_cast<unsigned long>(clientId_), static_cast<unsigned long>(flags),
          engine_ && engine_->ready());
    const HRESULT langBarResult = initializeLangBar();
    Trace("InitializeLangBar hr=0x%08lX",
          static_cast<unsigned long>(langBarResult));
    HRESULT result = adviseSinks();
    if (SUCCEEDED(result)) {
        ComPtr<ITfDocumentMgr> focused;
        ComPtr<ITfContext> context;
        if (SUCCEEDED(threadManager_->GetFocus(&focused)) && focused &&
            SUCCEEDED(focused->GetTop(&context)) && context) {
            const HRESULT textEditResult = adviseTextEditSink(context.Get());
            Trace("AdviseTextEdit hr=0x%08lX",
                  static_cast<unsigned long>(textEditResult));
        }
        const HRESULT providerResult = adviseFunctionProvider();
        Trace("AdviseFunctionProvider hr=0x%08lX",
              static_cast<unsigned long>(providerResult));
    }
    Trace("AdviseSinks hr=0x%08lX", static_cast<unsigned long>(result));
    if (SUCCEEDED(result)) {
        applyStartupInputMode();
    }
    if (FAILED(result)) {
        closeSymbols(); cancelInput(false); clearCandidateWindow();
        if (symbolDispatchWindow_) DestroyWindow(symbolDispatchWindow_);
        if (modeWindow_) DestroyWindow(modeWindow_);
        unadviseFunctionProvider();
        unadviseSinks();
        uninitializeLangBar();
        engine_.reset();
        sharedInputMethod_.reset();
        sharedOutputState_.reset();
        sharedCangjieSettings_.reset();
        sharedSimplexSettings_.reset();
        sharedRuntimePreferences_.reset();
        lastLocalInputMethod_.clear();
        threadManager_.Reset();
        clientId_ = TF_CLIENTID_NULL;
    }
    return result;
}

STDMETHODIMP TextService::Deactivate() {
    Trace("Deactivate");
    candidateEscapeContext_.Reset();
    closeSymbols();
    if (symbolDispatchWindow_) DestroyWindow(symbolDispatchWindow_);
    cancelInput(false); abandonComposition(); clearSuspendedInput();
    if (modeWindow_) DestroyWindow(modeWindow_);
    unadviseFunctionProvider();
    unadviseSinks();
    uninitializeLangBar();
    engine_.reset();
    sharedInputMethod_.reset();
    sharedOutputState_.reset();
    sharedCangjieSettings_.reset();
    sharedSimplexSettings_.reset();
    sharedRuntimePreferences_.reset();
    outputSettingsInitialized_ = false;
    lastLocalInputMethod_.clear();
    threadManager_.Reset();
    clientId_ = TF_CLIENTID_NULL;
    compositionDisplayAttributeAtom_ = TF_INVALID_GUIDATOM;
    return S_OK;
}

HRESULT TextService::adviseSinks() {
    ComPtr<ITfKeystrokeMgr> keystrokes;
    HRESULT result = threadManager_.As(&keystrokes);
    if (FAILED(result)) return result;
    result = keystrokes->AdviseKeyEventSink(clientId_, this, TRUE);
    if (FAILED(result)) return result;
    keyEventSinkAdvised_ = true;
    preserveSymbolShortcut();

    ComPtr<ITfSource> source;
    result = threadManager_.As(&source);
    if (FAILED(result)) {
        keystrokes->UnadviseKeyEventSink(clientId_);
        return result;
    }
    result = source->AdviseSink(IID_ITfThreadMgrEventSink,
                                static_cast<ITfThreadMgrEventSink*>(this),
                                &threadManagerCookie_);
    if (SUCCEEDED(result)) result=source->AdviseSink(IID_ITfThreadFocusSink,
        static_cast<ITfThreadFocusSink*>(this), &threadFocusCookie_);
    if (FAILED(result)) {
        if (threadManagerCookie_!=TF_INVALID_COOKIE) {
            source->UnadviseSink(threadManagerCookie_); threadManagerCookie_=TF_INVALID_COOKIE;
        }
        keystrokes->UnadviseKeyEventSink(clientId_);
    }
    if (SUCCEEDED(result)) {
        const HRESULT modeResult = adviseInputModeSink();
        Trace("AdviseInputMode hr=0x%08lX", static_cast<unsigned long>(modeResult));
        if (FAILED(modeResult)) result=modeResult;
    }
    return result;
}

void TextService::unadviseSinks() {
    keyEventSinkAdvised_ = false;
    if (!threadManager_) return;
    unpreserveSymbolShortcut();
    unadviseTextEditSink();
    unadviseInputModeSink();
    if (threadFocusCookie_!=TF_INVALID_COOKIE) {
        ComPtr<ITfSource> source;
        if (SUCCEEDED(threadManager_.As(&source))) source->UnadviseSink(threadFocusCookie_);
        threadFocusCookie_=TF_INVALID_COOKIE;
    }
    ComPtr<ITfKeystrokeMgr> keystrokes;
    if (SUCCEEDED(threadManager_.As(&keystrokes)) && clientId_ != TF_CLIENTID_NULL) {
        keystrokes->UnadviseKeyEventSink(clientId_);
    }
    if (threadManagerCookie_ != TF_INVALID_COOKIE) {
        ComPtr<ITfSource> source;
        if (SUCCEEDED(threadManager_.As(&source))) {
            source->UnadviseSink(threadManagerCookie_);
        }
        threadManagerCookie_ = TF_INVALID_COOKIE;
    }
}

HRESULT TextService::adviseTextEditSink(ITfContext* context) {
    if (textEditContext_.Get() == context &&
        (textEditCookie_ != TF_INVALID_COOKIE || textLayoutCookie_ != TF_INVALID_COOKIE)) {
        return S_OK;
    }
    unadviseTextEditSink();
    if (!context) return S_OK;

    ComPtr<ITfSource> source;
    HRESULT result = context->QueryInterface(IID_PPV_ARGS(&source));
    if (FAILED(result)) return result;
    result = source->AdviseSink(IID_ITfTextEditSink,
                                static_cast<ITfTextEditSink*>(this),
                                &textEditCookie_);
    const HRESULT layoutResult = source->AdviseSink(IID_ITfTextLayoutSink,
        static_cast<ITfTextLayoutSink*>(this), &textLayoutCookie_);
    if (SUCCEEDED(result) || SUCCEEDED(layoutResult)) textEditContext_ = context;
    Trace("AdviseTextLayout hr=0x%08lX", static_cast<unsigned long>(layoutResult));
    return result;
}

void TextService::unadviseTextEditSink() {
    if (textEditContext_) {
        ComPtr<ITfSource> source;
        if (SUCCEEDED(textEditContext_.As(&source))) {
            if (textEditCookie_ != TF_INVALID_COOKIE) source->UnadviseSink(textEditCookie_);
            if (textLayoutCookie_ != TF_INVALID_COOKIE) source->UnadviseSink(textLayoutCookie_);
        }
    }
    textEditCookie_ = TF_INVALID_COOKIE;
    textLayoutCookie_ = TF_INVALID_COOKIE;
    clearCandidateWindow();
    textEditContext_.Reset();
}

HRESULT TextService::adviseInputModeSink() {
    ComPtr<ITfCompartmentMgr> manager;
    HRESULT result = threadManager_.As(&manager);
    if (FAILED(result)) return result;
    ComPtr<ITfCompartment> compartment;
    result = manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,
                                     &compartment);
    if (FAILED(result)) return result;
    ComPtr<ITfSource> source;
    result = compartment.As(&source);
    if (FAILED(result)) return result;
    result = source->AdviseSink(IID_ITfCompartmentEventSink,
                                static_cast<ITfCompartmentEventSink*>(this),
                                &inputModeCookie_);
    if (FAILED(result)) return result;

    ComPtr<ITfCompartment> conversion;
    result = manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION,
                                     &conversion);
    if (FAILED(result)) return S_OK;
    ComPtr<ITfSource> conversionSource;
    result = conversion.As(&conversionSource);
    if (FAILED(result)) return S_OK;
    const HRESULT conversionResult = conversionSource->AdviseSink(
        IID_ITfCompartmentEventSink, static_cast<ITfCompartmentEventSink*>(this),
        &conversionModeCookie_);
    Trace("AdviseConversionMode hr=0x%08lX",
          static_cast<unsigned long>(conversionResult));
    return S_OK;
}

void TextService::unadviseInputModeSink() {
    if (!threadManager_) return;
    ComPtr<ITfCompartmentMgr> manager;
    ComPtr<ITfCompartment> compartment;
    ComPtr<ITfSource> source;
    if (inputModeCookie_ != TF_INVALID_COOKIE &&
        SUCCEEDED(threadManager_.As(&manager)) &&
        SUCCEEDED(manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,
                                         &compartment)) &&
        SUCCEEDED(compartment.As(&source))) {
        source->UnadviseSink(inputModeCookie_);
    }
    inputModeCookie_ = TF_INVALID_COOKIE;

    ComPtr<ITfCompartment> conversion;
    ComPtr<ITfSource> conversionSource;
    if (conversionModeCookie_ != TF_INVALID_COOKIE && manager &&
        SUCCEEDED(manager->GetCompartment(
            GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION, &conversion)) &&
        SUCCEEDED(conversion.As(&conversionSource))) {
        conversionSource->UnadviseSink(conversionModeCookie_);
    }
    conversionModeCookie_ = TF_INVALID_COOKIE;
}

HRESULT TextService::adviseFunctionProvider() {
    if (!threadManager_) return E_UNEXPECTED;
    ComPtr<ITfSourceSingle> source;
    HRESULT result = threadManager_.As(&source);
    if (FAILED(result)) return result;
    return source->AdviseSingleSink(clientId_, IID_ITfFunctionProvider,
                                    static_cast<ITfFunctionProvider*>(this));
}

void TextService::unadviseFunctionProvider() {
    if (!threadManager_ || clientId_ == TF_CLIENTID_NULL) return;
    ComPtr<ITfSourceSingle> source;
    if (SUCCEEDED(threadManager_.As(&source))) {
        source->UnadviseSingleSink(clientId_, IID_ITfFunctionProvider);
    }
}

HRESULT TextService::initializeLangBar() {
    if (!threadManager_) return E_UNEXPECTED;
    ComPtr<ITfLangBarItemMgr> manager;
    HRESULT result = threadManager_.As(&manager);
    if (FAILED(result)) return result;

    auto* modeIcon = LangBarButton::CreateInputMode(this);
    auto* switchLanguage = new (std::nothrow) LangBarButton(
        this, kLangBarSwitchLanguageGuid, LangBarButton::Kind::SwitchLanguage);
    auto* fullHalf = new (std::nothrow)
        LangBarButton(this, kLangBarFullHalfGuid, LangBarButton::Kind::FullHalf);
    auto* settings = new (std::nothrow)
        LangBarButton(this, kLangBarSettingsGuid, LangBarButton::Kind::Settings);
    {
        std::lock_guard<std::mutex> lock(langBarMutex_);
        modeIconButton_ = modeIcon;
        switchLanguageButton_ = switchLanguage;
        fullHalfButton_ = fullHalf;
        settingsButton_ = settings;
    }
    if (!modeIcon || !switchLanguage || !fullHalf || !settings) {
        uninitializeLangBar();
        return E_OUTOFMEMORY;
    }

    LangBarButton* buttons[] = {modeIcon, switchLanguage, fullHalf, settings};
    for (LangBarButton* button : buttons) {
        result = manager->AddItem(button);
        if (FAILED(result)) {
            uninitializeLangBar();
            return result;
        }
    }
    return S_OK;
}

void TextService::uninitializeLangBar() {
    ComPtr<ITfLangBarItemMgr> manager;
    if (threadManager_) threadManager_.As(&manager);
    std::array<LangBarButton*, 4> buttons{};
    {
        std::lock_guard<std::mutex> lock(langBarMutex_);
        buttons = {modeIconButton_, switchLanguageButton_, fullHalfButton_,
                   settingsButton_};
        modeIconButton_ = nullptr;
        switchLanguageButton_ = nullptr;
        fullHalfButton_ = nullptr;
        settingsButton_ = nullptr;
    }
    for (LangBarButton* button : buttons) {
        if (!button) continue;
        if (manager) manager->RemoveItem(button);
        button->Release();
    }
}

void TextService::refreshLangBar() {
    preserveSymbolShortcut();
    std::array<LangBarButton*, 4> buttons{};
    {
        std::lock_guard<std::mutex> lock(langBarMutex_);
        buttons = {modeIconButton_, switchLanguageButton_, fullHalfButton_,
                   settingsButton_};
        for (LangBarButton* button : buttons) {
            if (button) button->AddRef();
        }
    }
    for (LangBarButton* button : buttons) {
        if (!button) continue;
        button->update();
        button->Release();
    }
}

void TextService::applyStartupInputMode() {
    setChineseMode(ResolveStartupChineseMode(threadManager_.Get(), clientId_, immersiveMode_,
                                            LoadFrontendSettings().defaultChineseMode));
    setFullWidthMode(false);
}

void TextService::setChineseMode(bool enabled) {
    requestModeChange(ModeChange::Chinese,enabled);
}
HRESULT TextService::publishChineseMode(bool enabled) {
    HRESULT result=S_OK;
    ChineseModeWriteStatus status;
    ComPtr<ITfCompartmentMgr> manager;
    if (threadManager_) {
        result=threadManager_.As(&manager);
        if (FAILED(result)) { scheduleModeRecovery(chineseMode_,fullWidthMode_); return result; }
        updatingModeCompartments_=true;
        result=WriteChineseMode(manager.Get(),clientId_,enabled,&status);
        updatingModeCompartments_=false;
    }
    if (FAILED(result)) {
        scheduleModeRecovery(chineseMode_,fullWidthMode_);
        Trace("InputMode write failed hr=0x%08lX partial=%d rollback=0x%08lX",static_cast<unsigned long>(result),
              status.partiallyWritten,static_cast<unsigned long>(status.rollback));
        return result;
    }
    chineseMode_=enabled; resetShiftGesture();
    if (modeRecoveryPending_ && !modeRecoveryRunning_) {
        recoveryChinese_=chineseMode_; recoveryFullWidth_=fullWidthMode_;
    }
    refreshLangBar();
    return S_OK;
}
void TextService::toggleChineseMode() { setChineseMode(!projectedChineseMode()); }

void TextService::scheduleModeRecovery(bool chinese,bool fullWidth) {
    if (!threadManager_) return;
    const bool first=!modeRecoveryPending_;
    modeRecoveryPending_=true;
    if (!modeRecoveryRunning_) { recoveryChinese_=chinese; recoveryFullWidth_=fullWidth; }
    // One deferred attempt per failure episode. Persistent denial is retried
    // only on later focus/input activity, never by reposting an endless loop.
    if (first && !modeRecoveryRunning_) postModePump();
}

void TextService::retryModeRecovery() {
    if (!modeRecoveryPending_ || modeRecoveryRunning_ || inModeNotification_ || !threadManager_) return;
    modeRecoveryRunning_=true;
    const bool chinese=recoveryChinese_,width=recoveryFullWidth_;
    const auto chineseResult=publishChineseMode(chinese);
    const auto widthResult=setFullWidthMode(width);
    modeRecoveryPending_=FAILED(chineseResult) || FAILED(widthResult);
    modeRecoveryRunning_=false;
    if (modeRecoveryPending_) Trace("Mode recovery pending chinese=0x%08lX width=0x%08lX",
        static_cast<unsigned long>(chineseResult),static_cast<unsigned long>(widthResult));
}

HRESULT TextService::setFullWidthMode(bool enabled) {
    HRESULT result = S_OK;
    ComPtr<ITfCompartmentMgr> manager;
    ComPtr<ITfCompartment> compartment;
    if (threadManager_) {
        result=threadManager_.As(&manager);
        if (FAILED(result)) { scheduleModeRecovery(chineseMode_,fullWidthMode_); return result; }
        result=manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION, &compartment);
        if (FAILED(result)) { scheduleModeRecovery(chineseMode_,fullWidthMode_); return result; }
        LONG mode = 0;
        VARIANT current;
        VariantInit(&current);
        result=compartment->GetValue(&current);
        const bool valid=current.vt==VT_I4;
        const LONG previous=valid ? current.lVal : 0;
        if (SUCCEEDED(result) && current.vt == VT_I4) {
            mode = current.lVal;
        }
        if (SUCCEEDED(result) && !valid && current.vt!=VT_EMPTY) result=E_INVALIDARG;
        VariantClear(&current);
        if (FAILED(result)) { scheduleModeRecovery(chineseMode_,fullWidthMode_); return result; }
        if (enabled) {
            mode |= TF_CONVERSIONMODE_FULLSHAPE;
        } else {
            mode &= ~TF_CONVERSIONMODE_FULLSHAPE;
        }
        VARIANT value;
        VariantInit(&value);
        value.vt = VT_I4;
        value.lVal = mode;
        updatingModeCompartments_=true;
        result = valid && previous==mode ? S_OK : compartment->SetValue(clientId_, &value);
        updatingModeCompartments_=false;
    }
    Trace("InputWidth full=%d hr=0x%08lX", enabled,
          static_cast<unsigned long>(result));
    if (FAILED(result)) { scheduleModeRecovery(chineseMode_,fullWidthMode_); return result; }
    fullWidthMode_ = enabled;
    if (modeRecoveryPending_ && !modeRecoveryRunning_) {
        recoveryChinese_=chineseMode_; recoveryFullWidth_=fullWidthMode_;
    }
    refreshLangBar();
    return S_OK;
}

void TextService::toggleFullWidthMode() { requestModeChange(ModeChange::Width,!projectedWidthMode()); }

bool TextService::selectInputMethod(const char* identifier) {
    if (!IsInputMethodVisible(identifier) || !IsInputMethodAvailable(identifier)) return false;
    return requestModeChange(ModeChange::Method,true,identifier);
}

void TextService::syncInputMethod() {
    if (!threadManager_ || syncingInputMethod_) return;
    if ((resyncHostMode_ || modeRecoveryPending_ || restoreHostMode_) && !inModeNotification_) pumpInput();
    syncingInputMethod_=true;
    SyncRuntimePreferences(sharedRuntimePreferences_, clientId_, immersiveMode_);
    syncOutputSettings();
    SyncTablePreviewSettings(sharedCangjieSettings_, clientId_, immersiveMode_);
    SyncTablePreviewSettings(sharedSimplexSettings_, clientId_, immersiveMode_, true);
    const auto local=ObservedInputMethod();
    const auto* shared=sharedInputMethod_.read();
    std::string desired=local;
    if (shared && (immersiveMode_ || lastLocalInputMethod_.empty() || local==lastLocalInputMethod_)) desired=shared->identifier;
    // A visibility update can hide the shared method while a private profile
    // still selects it. Pick a visible method before adopting that stale state.
    if (!IsInputMethodVisible(desired.c_str())) {
        desired.clear();
        if (IsInputMethodVisible(local.c_str()) && IsInputMethodAvailable(local.c_str())) desired=local;
        else for (const auto& method : kInputMethods)
            if (IsInputMethodVisible(method.identifier) && IsInputMethodAvailable(method.identifier)) {
                desired=method.identifier; break;
            }
    }
    std::string projected=effectiveInputMethod_;
    auto projectedSignature=effectiveSettingsSignature_;
    for (const auto& op : inputQueue_)
        if (op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Method) {
            projected=op->method; projectedSignature=op->settingsSignature;
        }
    // An explicit queued choice has not yet been published to the profile or
    // shared compartment. Observing those unchanged values must not undo it.
    if (projected!=effectiveInputMethod_ && desired==effectiveInputMethod_ &&
        local==lastLocalInputMethod_ && IsInputMethodVisible(projected.c_str())) desired=projected;
    const auto signature=EngineSettingsSignature(desired);
    if (IsInputMethodAvailable(desired.c_str()) &&
        (desired!=projected || signature!=projectedSignature))
        requestModeChange(ModeChange::Method,projectedChineseMode(),desired);
    lastLocalInputMethod_=local;
    syncingInputMethod_=false;
    preserveSymbolShortcut();
}

void TextService::syncOutputSettings() {
    const bool local = LoadFrontendSettings().simplifiedChineseOutput;
    const auto shared = sharedOutputState_.read();
    bool next = local;
    if ((!immersiveMode_ && outputSettingsInitialized_ && local != lastLocalSimplifiedOutput_) ||
        (!shared && !immersiveMode_)) {
        sharedOutputState_.write(clientId_, local);
    } else if (shared) {
        next = *shared;
        if (!immersiveMode_ && next != local) SaveSimplifiedOutputPreference(next);
    }
    if (!outputSettingsInitialized_) {
        simplifiedOutput_=next;
    } else {
        bool projected=simplifiedOutput_;
        for (const auto& op : inputQueue_) if (op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Simplified) projected=op->enabled;
        if (projected!=simplifiedOutput_ && next==simplifiedOutput_ &&
            local==lastLocalSimplifiedOutput_) next=projected;
        if (next!=projected) requestModeChange(ModeChange::Simplified,next);
    }
    lastLocalSimplifiedOutput_ = LoadFrontendSettings().simplifiedChineseOutput;
    outputSettingsInitialized_ = true;
}

void TextService::toggleSimplifiedOutput() {
    syncOutputSettings();
    bool next=!simplifiedOutput_;
    for (const auto& op : inputQueue_) if (op->kind==InputOperation::Kind::Mode && op->change==ModeChange::Simplified) next=!op->enabled;
    requestModeChange(ModeChange::Simplified,next);
}

void TextService::closeSymbols() {
    symbolPanel_.hide();
    invalidateSymbolTarget();
}

void TextService::invalidateSymbolTarget() {
    symbolContext_.Reset();
    ++symbolGeneration_;
}

void TextService::preserveSymbolShortcut() {
    if (!keyEventSinkAdvised_ || !keyEventSinkForeground_ || !chineseMode_ ||
        !LoadFrontendSettings().symbolPanelShortcutEnabled) {
        unpreserveSymbolShortcut();
        return;
    }
    if (symbolShortcutPreserved_ || !threadManager_ || clientId_ == TF_CLIENTID_NULL) return;
    ComPtr<ITfKeystrokeMgr> keystrokes;
    HRESULT result = threadManager_.As(&keystrokes);
    constexpr wchar_t description[] = L"符號表";
    if (SUCCEEDED(result)) result = keystrokes->PreserveKey(clientId_, kSymbolShortcutGuid,
        &kSymbolShortcut, description, static_cast<ULONG>(std::size(description) - 1));
    symbolShortcutPreserved_ = SUCCEEDED(result);
    // A conflicting shortcut must not prevent the input method from activating.
    Trace("PreserveSymbolShortcut hr=0x%08lX", static_cast<unsigned long>(result));
}

void TextService::unpreserveSymbolShortcut() {
    if (!symbolShortcutPreserved_) return;
    ComPtr<ITfKeystrokeMgr> keystrokes;
    if (threadManager_ && SUCCEEDED(threadManager_.As(&keystrokes)))
        keystrokes->UnpreserveKey(kSymbolShortcutGuid, &kSymbolShortcut);
    symbolShortcutPreserved_ = false;
}

bool TextService::isSymbolShortcutKey(const KeyEvent& event) const {
    // Right Alt can represent AltGr text input. Do not reserve that as a command.
    return event.virtualKey == VK_OEM_COMMA && event.control && event.alt && !event.shift &&
        !IsKeyDown(VK_RMENU) && !IsKeyDown(VK_LWIN) && !IsKeyDown(VK_RWIN);
}

bool TextService::handleSymbolShortcut(ITfContext* context) {
    if (!keyEventSinkForeground_ || !chineseMode_ || !LoadFrontendSettings().symbolPanelShortcutEnabled) return false;
    if (!isFocusedContext(context) || !IsInputContextEnabled(context)) return false;
    resetShiftGesture();
    // Autorepeat or duplicate delivery must not rebuild an already visible panel.
    const HRESULT result = showSymbols();
    Trace("SymbolShortcut show hr=0x%08lX", static_cast<unsigned long>(result));
    return result == S_OK;
}

HRESULT TextService::showSymbols() {
    if (!threadManager_ || clientId_ == TF_CLIENTID_NULL) {
        Trace("ShowSymbols rejected: inactive service"); return E_UNEXPECTED;
    }
    ComPtr<ITfDocumentMgr> document;
    if (FAILED(threadManager_->GetFocus(&document)) || !document) {
        Trace("ShowSymbols rejected: no focused document"); return E_UNEXPECTED;
    }
    ComPtr<ITfContext> context;
    if (FAILED(document->GetTop(&context)) || !context) {
        Trace("ShowSymbols rejected: no top context"); return E_UNEXPECTED;
    }
    if (!isFocusedContext(context.Get()) || !IsInputContextEnabled(context.Get())) {
        Trace("ShowSymbols rejected: unfocused or disabled context"); return E_UNEXPECTED;
    }
    // The palette uses our independent dispatch window as owner. A valid TSF
    // document can be windowless (GetWnd succeeds with NULL); requiring an
    // editor HWND here wrongly rejects both the menu and preserved shortcut.
    if (!ensureSymbolDispatch()) {
        Trace("ShowSymbols rejected: dispatch creation error=%lu",GetLastError()); return E_UNEXPECTED;
    }
    if (const HWND existing=SymbolPanel::restoreVisibleWindow()) {
        Trace("ShowSymbols reusing hwnd=%p",existing); return S_OK;
    }
    closeSymbols();
    POINT point; GetCursorPos(&point);
    RECT anchor{point.x, point.y, point.x, point.y};
    const auto open=[&](HWND owner) {
        return symbolPanel_.show(owner,anchor,[this](const std::wstring& text) { routeSymbol(text); },
            [this] { return symbolTargetAvailable(); });
    };
    // Shell-managed/AppContainer hosts can cloak independent hidden owners.
    // Prefer the document owner only in that case; desktop palettes retain
    // the independent owner that survives minimizing the original editor.
    HWND owner=symbolDispatchWindow_;
    if (SymbolPanel::windowCloaked(owner)) {
        const HWND documentOwner=ResolvePopupOwner(context.Get());
        if (documentOwner && !SymbolPanel::windowCloaked(documentOwner)) owner=documentOwner;
    }
    bool opened=open(owner);
    if (!opened && owner==symbolDispatchWindow_) {
        const HWND documentOwner=ResolvePopupOwner(context.Get());
        if (documentOwner && !SymbolPanel::windowCloaked(documentOwner)) opened=open(documentOwner);
    }
    if (!opened) {
        Trace("ShowSymbols failed: panel creation error=%lu",GetLastError()); closeSymbols(); return E_FAIL;
    }
    Trace("ShowSymbols opened");
    return S_OK;
}

HRESULT TextService::insertSymbol(TfEditCookie cookie, ITfContext* context,
                                  const std::wstring& text, unsigned long generation) {
    if (!threadManager_ || generation != symbolGeneration_ || symbolContext_.Get() != context) return S_FALSE;
    if (!keyEventSinkForeground_ || !isFocusedContext(context) || !IsInputContextEnabled(context)) {
        invalidateSymbolTarget(); return S_FALSE;
    }
    ComPtr<ITfDocumentMgr> document;
    ComPtr<ITfContext> focused;
    if (FAILED(threadManager_->GetFocus(&document)) || !document ||
        FAILED(document->GetTop(&focused)) || focused.Get() != context) { invalidateSymbolTarget(); return S_FALSE; }
    auto result = commitCompositionForModeSwitch(cookie, context);
    if (FAILED(result)) return result;
    // Symbols bypass width conversion and learning; commitText applies only Han conversion.
    retainedInputResult_=std::make_unique<EngineResult>(); retainedInputResult_->committedText=text;
    retainedInputContext_=context; retainedCommitWritten_=false;
    return retryInputResult(cookie,context);
}

KeyEvent TextService::translateKey(WPARAM wparam, LPARAM lparam) const {
    KeyEvent event;
    event.virtualKey = static_cast<UINT>(wparam);
    event.shift = IsKeyDown(VK_SHIFT);
    event.control = IsKeyDown(VK_CONTROL);
    event.alt = IsKeyDown(VK_MENU);
    event.capsLock = (GetKeyState(VK_CAPITAL) & 1) != 0;
    event.numLock = (GetKeyState(VK_NUMLOCK) & 1) != 0;

    BYTE keyboardState[256]{};
    if (!GetKeyboardState(keyboardState)) return event;
    wchar_t characters[8]{};
    const UINT scanCode = static_cast<UINT>((lparam >> 16) & 0xff);
    const int length = ToUnicodeEx(event.virtualKey, scanCode, keyboardState,
                                   characters, static_cast<int>(std::size(characters)),
                                   4, GetKeyboardLayout(0));
    if (length > 0) event.text.assign(characters, characters + length);
    return event;
}

bool TextService::isPotentialKey(const KeyEvent& event) const {
    if (!inputQueue_.empty()) return orderedPrintableKey(event);
    if (isFullWidthCharacterKey(event)) return true;
    if (!chineseMode_ || !engine_ || !engine_->ready()) return false;
    // Outside a real TSF composition, application editing/navigation keys
    // belong to the host. Returning TRUE from OnTestKeyDown alone is enough
    // for some hosts to lose the key even if OnKeyDown later returns FALSE.
    if (!composition_ && !candidateActive_ && IsHostEditingKey(event.virtualKey)) {
        return !event.control && !event.alt && hasSuspendedInput();
    }
    if (IsInputMethodControlKey(event,effectiveInputMethod_)) return true;
    return engine_->wantsKey(event);
}

bool TextService::isModeToggleKey(const KeyEvent& event) const {
    if (!event.control || event.alt) return false;
    if (event.virtualKey == VK_SPACE) return true;
    return event.virtualKey == VK_OEM_5 && !event.shift &&
           LoadFrontendSettings().toggleWithControlBackslash;
}

bool TextService::isWidthToggleKey(const KeyEvent& event) const {
    return event.virtualKey == VK_SPACE && event.shift && !event.control &&
           !event.alt;
}

bool TextService::isFullWidthCharacterKey(const KeyEvent& event) const {
    return fullWidthMode_ && !event.control && !event.alt &&
           PrintableCharacter(event) != 0;
}

STDMETHODIMP TextService::OnSetFocus(BOOL foreground) {
    keyEventSinkForeground_=foreground != FALSE;
    if (foreground) syncInputMethod();
    if (!foreground) {
        candidateEscapeContext_.Reset();
        suspendComposition(true); observeSuspendedFocus(nullptr);
        unpreserveSymbolShortcut();
        invalidateSymbolTarget();
        clearCandidateWindow();
        resetShiftGesture();
        cancelInput(); abandonComposition();
    }
    return S_OK;
}

bool TextService::isFocusedContext(ITfContext* context) const {
    if (!uiThreadFocused_ || !threadManager_ || !context) return false;
    BOOL focused=FALSE;
    ComPtr<ITfDocumentMgr> document;
    ComPtr<ITfContext> top;
    return SUCCEEDED(threadManager_->IsThreadFocus(&focused)) && focused &&
        SUCCEEDED(threadManager_->GetFocus(&document)) && document &&
        SUCCEEDED(document->GetTop(&top)) && top.Get()==context;
}

STDMETHODIMP TextService::OnKillThreadFocus() {
    uiThreadFocused_=false;
    candidateEscapeContext_.Reset();
    observeSuspendedFocus(nullptr);
    invalidateSymbolTarget(); hideCandidateUi();
    resetShiftGesture();
    // UI focus loss is not destruction of the host's composition. Keep text
    // and engine state; document/context/TIP changes already cancel input.
    return S_OK;
}

STDMETHODIMP TextService::OnSetThreadFocus() {
    uiThreadFocused_=true;
    ensureSymbolDispatch();
    if (resyncHostMode_ || modeRecoveryPending_ || restoreHostMode_) pumpInput();
    preserveSymbolShortcut();
    if (candidateActive_ && isFocusedContext(candidateContext_.Get()))
        OnLayoutChange(candidateContext_.Get(),TF_LC_CHANGE,nullptr);
    return S_OK;
}

void TextService::resetShiftGesture() {
    shiftTogglePending_ = false;
    shiftDown_ = false;
    shiftKey_ = 0;
    shiftPressedAt_ = 0;
    shiftContext_.Reset();
}

bool TextService::shiftGestureReady(ITfContext* context, UINT key, ULONGLONG now) const {
    return shiftTogglePending_ && shiftDown_ && context == shiftContext_.Get() && key == shiftKey_ &&
        now >= shiftPressedAt_ && (!shiftTimeoutMilliseconds_ || now - shiftPressedAt_ <= shiftTimeoutMilliseconds_);
}

bool TextService::consumeCandidateEscapeRepeat(ITfContext* context, LPARAM lparam) {
    if (!(static_cast<ULONG_PTR>(lparam) & (1ULL << 30))) {
        // A fresh press also recovers from a release that TSF did not deliver.
        candidateEscapeContext_.Reset();
        return false;
    }
    return context && context == candidateEscapeContext_.Get();
}

STDMETHODIMP TextService::OnTestKeyDown(ITfContext* context, WPARAM wparam, LPARAM lparam,
                                        BOOL* eaten) {
    if (!eaten) return E_INVALIDARG;
    *eaten=FALSE;
    if (wparam == VK_ESCAPE && consumeCandidateEscapeRepeat(context, lparam)) {
        shiftTogglePending_ = false;
        *eaten = TRUE;
        return S_OK;
    }
    if (!IsInputContextEnabled(context)) { resetShiftGesture(); return S_OK; }
    syncInputMethod();
    const KeyEvent event = translateKey(wparam, lparam);
    // Observe every chord, including keys handled by the symbol panel below.
    if (!IsShiftKey(event.virtualKey)) shiftTogglePending_ = false;
    if (isSymbolShortcutKey(event)) {
        *eaten = keyEventSinkForeground_ && chineseMode_ &&
            LoadFrontendSettings().symbolPanelShortcutEnabled && isFocusedContext(context);
        return S_OK;
    }
    if (event.virtualKey == VK_ESCAPE && SymbolPanel::visibleWindow()) { *eaten = TRUE; return S_OK; }
    if (IsShiftKey(event.virtualKey)) {
        const UINT side = ShiftSide(event.virtualKey, lparam);
        if (!LoadFrontendSettings().toggleWithShift || ShiftChord(side)) {
            shiftTogglePending_ = false;
            return S_OK;
        }
        // TSF must call OnKeyDown, which leaves the modifier available to the host.
        *eaten = TRUE;
        return S_OK;
    }
    *eaten = isModeToggleKey(event) || isWidthToggleKey(event) ||
             isPotentialKey(event);
    Trace("TestKeyDown vk=%u textLen=%zu shift=%d ctrl=%d alt=%d caps=%d mode=%d eaten=%d",
          event.virtualKey, event.text.size(), event.shift, event.control,
          event.alt, event.capsLock, chineseMode_, *eaten);
    return S_OK;
}

STDMETHODIMP TextService::OnTestKeyUp(ITfContext* context, WPARAM wparam, LPARAM lparam,
                                      BOOL* eaten) {
    if (!eaten) return E_INVALIDARG;
    *eaten=FALSE;
    if (wparam == VK_ESCAPE && context && context == candidateEscapeContext_.Get()) {
        *eaten = TRUE;
        return S_OK;
    }
    if (!IsInputContextEnabled(context)) { resetShiftGesture(); return S_OK; }
    if (IsShiftKey(static_cast<UINT>(wparam))) {
        const UINT side = ShiftSide(static_cast<UINT>(wparam), lparam);
        *eaten = !ShiftChord(side) && shiftGestureReady(context, side, GetTickCount64());
        if (!*eaten) resetShiftGesture();
    }
    return S_OK;
}

STDMETHODIMP TextService::OnKeyDown(ITfContext* context, WPARAM wparam, LPARAM lparam,
                                    BOOL* eaten) {
    if (!context || !eaten) return E_INVALIDARG;
    *eaten=FALSE;
    if (wparam == VK_ESCAPE && consumeCandidateEscapeRepeat(context, lparam)) {
        shiftTogglePending_ = false;
        *eaten = TRUE;
        return S_OK;
    }
    if (!IsInputContextEnabled(context)) { invalidateSymbolTarget(); hideCandidateUi(); resetShiftGesture(); return S_OK; }
    syncInputMethod();
    KeyEvent event = translateKey(wparam, lparam);
    if (!IsShiftKey(event.virtualKey)) shiftTogglePending_ = false;
    if (isSymbolShortcutKey(event)) {
        *eaten = handleSymbolShortcut(context);
        return S_OK;
    }
    if (event.virtualKey == VK_ESCAPE) if (const HWND panel=SymbolPanel::visibleWindow()) {
        PostMessageW(panel,WM_CLOSE,0,0); invalidateSymbolTarget(); *eaten=TRUE; return S_OK;
    }
    if (IsShiftKey(event.virtualKey)) {
        const UINT side = ShiftSide(event.virtualKey, lparam);
        const auto settings = LoadFrontendSettings();
        if (shiftDown_) {
            if (side != shiftKey_ || ShiftChord(side)) shiftTogglePending_ = false;
            return S_OK; // Repeats cannot re-arm a cancelled gesture or restart its clock.
        }
        shiftDown_ = true;
        shiftKey_ = side;
        shiftContext_ = context;
        shiftPressedAt_ = GetTickCount64();
        shiftTimeoutMilliseconds_ = settings.shiftToggleTimeoutMilliseconds;
        shiftTogglePending_ = settings.toggleWithShift && !ShiftChord(side) &&
            !(static_cast<ULONG_PTR>(lparam) & (1ULL << 30));
        return S_OK;
    }
    if (isModeToggleKey(event)) {
        toggleChineseMode();
        *eaten = TRUE;
        return S_OK;
    }
    if (isWidthToggleKey(event)) {
        toggleFullWidthMode();
        *eaten = TRUE;
        return S_OK;
    }
    if (!isPotentialKey(event)) return S_OK;
    const UINT virtualKey = event.virtualKey;
    const size_t textLength = event.text.size();

    // The phonetic candidate panel may still be active after text is committed,
    // while the associated phrases are anchored to the same context.
    const bool trackCandidateEscape = virtualKey == VK_ESCAPE &&
        !(static_cast<ULONG_PTR>(lparam) & (1ULL << 30)) &&
        !event.shift && !event.control && !event.alt && chineseMode_ &&
        candidateActive_ && candidateContext_.Get() == context &&
        (effectiveInputMethod_ == "TraditionalMandarin" || effectiveInputMethod_ == "SmartMandarin") &&
        LoadFrontendSettings().consumeCandidateEscapeUntilRelease;
    // Record the press before requesting the edit so reentrant focus changes
    // can clear it. Keep it only for a key the service agreed to handle.
    if (trackCandidateEscape) candidateEscapeContext_ = context;
    *eaten=requestKey(context,event);
    if (trackCandidateEscape && !*eaten) candidateEscapeContext_.Reset();
    Trace("KeyDown vk=%u textLen=%zu eaten=%d mode=%d",virtualKey,textLength,*eaten,chineseMode_);
    // ITfKeyEventSink callbacks must not leak a transient context-lock error
    // back to TSF. If no edit session was accepted, leave the key uneaten so
    // the application can handle it normally.
    return S_OK;
}

STDMETHODIMP TextService::OnKeyUp(ITfContext* context, WPARAM wparam, LPARAM lparam, BOOL* eaten) {
    if (!eaten) return E_INVALIDARG;
    *eaten = FALSE;
    if (wparam == VK_ESCAPE && context && context == candidateEscapeContext_.Get()) {
        candidateEscapeContext_.Reset();
        *eaten = TRUE;
        return S_OK;
    }
    if (!IsInputContextEnabled(context)) { resetShiftGesture(); return S_OK; }
    if (IsShiftKey(static_cast<UINT>(wparam))) {
        const UINT side = ShiftSide(static_cast<UINT>(wparam), lparam);
        const bool toggle = !ShiftChord(side) && shiftGestureReady(context, side, GetTickCount64());
        resetShiftGesture();
        if (toggle) { toggleChineseMode(); *eaten = TRUE; }
    }
    return S_OK;
}

STDMETHODIMP TextService::OnPreservedKey(ITfContext* context, REFGUID guid, BOOL* eaten) {
    if (!eaten) return E_INVALIDARG;
    *eaten = FALSE;
    if (guid != kSymbolShortcutGuid) return S_OK;
    preserveSymbolShortcut();
    if (IsKeyDown(VK_RMENU) || IsKeyDown(VK_SHIFT) ||
        IsKeyDown(VK_LWIN) || IsKeyDown(VK_RWIN)) return S_OK;
    *eaten = handleSymbolShortcut(context);
    Trace("PreservedSymbolShortcut eaten=%d", *eaten);
    return S_OK;
}

HRESULT TextService::processKey(TfEditCookie editCookie, ITfContext* context,
                                const KeyEvent& event, bool* handled, bool* producedResult) {
    if (!context || !handled) return E_INVALIDARG;
    *handled=false;
    if (producedResult) *producedResult=false;
    if (composition_ && compositionContext_.Get() != context) {
        // A focus/context switch can happen without giving the old context a
        // writable edit cookie. Detach it before processing the new key so an
        // old composition cannot permanently block the new document.
        abandonComposition();
    }
    if (composition_ && compositionSimplifiedOutput_ != simplifiedOutput_) {
        const auto status = commitCompositionForModeSwitch(editCookie, context);
        if (FAILED(status)) return status;
    }
    EngineResult result;
    if (!chineseMode_) {
        if (event.control || event.alt || !PrintableCharacter(event)) return S_OK;
        result.handled = true;
        result.committedText = std::wstring(1, PrintableCharacter(event));
        if (fullWidthMode_) result.committedText=ToFullWidth(std::move(result.committedText));
    } else {
        if (!engine_) return E_UNEXPECTED;
        // Ask the host before mutating the engine. StartComposition is allowed
        // to succeed with a null result when the host refuses a composition.
        const bool numpad=event.virtualKey>=VK_NUMPAD0 && event.virtualKey<=VK_DIVIDE;
        if (!composition_ && chineseMode_ && !numpad &&
            (engine_->wantsKey(event) || IsInputMethodControlKey(event,effectiveInputMethod_))) {
            const auto status=ensureComposition(editCookie,context);
            if (FAILED(status)) return status;
        }
        result = engine_->handleKey(event);
        if (fullWidthMode_ && !result.committedText.empty()) {
            result.committedText = ToFullWidth(std::move(result.committedText));
        }
    }
    *handled = result.handled;
    Trace("Engine vk=%u handled=%d commitLen=%zu compositionLen=%zu candidates=%zu",
          event.virtualKey, result.handled, result.committedText.size(),
          result.compositionText.size(), result.candidates.size());
    if (!result.handled && result.committedText.empty()) {
        // Around filters can dismiss a candidate panel while deliberately
        // passing the key through to the host (for example, an arrow key that
        // closes associated-phrase suggestions). Keep the native candidate
        // window in sync even though no composition edit is required.
        updateCandidateWindow(editCookie, context, result);
        if (composition_ && result.compositionText.empty()) endComposition(editCookie,false);
        return S_OK;
    }
    if (result.beep && LoadFrontendSettings().playSoundOnTypingError) {
        MessageBeep(MB_OK);
    }
    retainedInputResult_=std::make_unique<EngineResult>(std::move(result));
    if (producedResult) *producedResult=true;
    retainedInputContext_=context; retainedCommitWritten_=false;
    const HRESULT status = retryInputResult(editCookie,context);
    Trace("UpdateComposition hr=0x%08lX", static_cast<unsigned long>(status));
    if (FAILED(status)) {
        // Retain the result and its write stage; Snapshot may already have
        // consumed committedText. Retrying must not handle/learn this key twice.
        return status;
    }
    return S_OK;
}

void TextService::rememberCompositionSelection(TfEditCookie cookie, ITfContext* context) {
    const auto generation=inputGeneration_;
    TF_SELECTION selection{}; ULONG fetched = 0;
    if (SUCCEEDED(context->GetSelection(cookie,TF_DEFAULT_SELECTION,1,&selection,&fetched)) && fetched) {
        ComPtr<ITfRange> selected; selected.Attach(selection.range);
        // A host may retain/move the range supplied to SetSelection. Never use
        // that live selection object as our remembered insertion target.
        ComPtr<ITfRange> copy;
        if (selected && SUCCEEDED(selected->Clone(&copy)) && generation==inputGeneration_ &&
            composition_ && compositionContext_.Get()==context) compositionHostSelection_=copy;
    }
}

HRESULT TextService::reconcileHostSelection(TfEditCookie cookie, ITfContext* context) {
    if (!composition_ || compositionContext_.Get()!=context || !compositionHostSelection_) return S_OK;
    const auto generation=inputGeneration_;
    const auto composition=composition_;
    const auto previousSelection=compositionHostSelection_;
    const auto previousText=compositionHostText_;
    const auto current=[&] {
        return generation==inputGeneration_ && composition_==composition && compositionContext_.Get()==context;
    };
    TF_SELECTION selection{}; ULONG fetched = 0;
    auto status=context->GetSelection(cookie,TF_DEFAULT_SELECTION,1,&selection,&fetched);
    if (FAILED(status)) return status;
    if (!fetched || !selection.range) return E_FAIL;
    ComPtr<ITfRange> selected; selected.Attach(selection.range);
    ComPtr<ITfRange> range;
    status=composition->GetRange(&range); if (FAILED(status)) return status;
    std::wstring text;
    status=RangeText(range.Get(),cookie,text); if (FAILED(status)) return status;
    LONG start=0,end=0;
    status=selected->CompareStart(cookie,previousSelection.Get(),TF_ANCHOR_START,&start);
    if (SUCCEEDED(status)) status=selected->CompareEnd(cookie,previousSelection.Get(),TF_ANCHOR_END,&end);
    if (FAILED(status)) return status;
    if (!current()) return E_ABORT;
    if (text==previousText && start==0 && end==0) return S_OK;

    BOOL empty=FALSE;
    status=selected->IsEmpty(cookie,&empty); if (FAILED(status)) return status;
    status=selected->CompareStart(cookie,range.Get(),TF_ANCHOR_START,&start);
    if (SUCCEEDED(status)) status=selected->CompareEnd(cookie,range.Get(),TF_ANCHOR_END,&end);
    if (FAILED(status)) return status;
    if (empty && start>=0 && end<=0 && text==previousText && !retainedInputResult_) {
        // Count actual UTF-16 text preceding the caret, not CompareStart's sign.
        ComPtr<ITfRange> prefix;
        status=range->Clone(&prefix); if (FAILED(status)) return status;
        status=prefix->ShiftEndToRange(cookie,selected.Get(),TF_ANCHOR_START);
        if (FAILED(status)) return status;
        std::wstring before;
        status=RangeText(prefix.Get(),cookie,before); if (FAILED(status)) return status;
        if (!current()) return E_ABORT;
        if (engine_ && engine_->setHostCursor(text,before.size())) {
            clearCandidateWindow();
            compositionHostSelection_=selected;
            Trace("Host selection synchronized offset=%zu",before.size());
            return S_OK;
        }
    }
    // Preserve the host's current text and selection. A pending/processed key
    // must not replay its old result after an external edit or target change.
    if (!current()) return E_ABORT;
    status=endComposition(cookie,false);
    if (FAILED(status) || generation!=inputGeneration_) return FAILED(status)?status:E_ABORT;
    clearCandidateWindow();
    if (engine_) engine_->reset();
    retainedInputResult_.reset(); retainedInputContext_.Reset(); retainedCommitRange_.Reset();
    retainedCommitWritten_=false; retainedCommitCaretSet_=false; retainedCommitNeedsEnd_=false;
    selection.range=selected.Get();
    Trace("Host selection left safe composition boundary; preserving visible text");
    return context->SetSelection(cookie,1,&selection);
}

HRESULT TextService::ensureComposition(TfEditCookie editCookie, ITfContext* context) {
    const auto generation=inputGeneration_;
    if (composition_) return compositionContext_.Get() == context ? S_OK : E_UNEXPECTED;
    compositionSimplifiedOutput_ = simplifiedOutput_;

    ComPtr<ITfInsertAtSelection> insertion;
    HRESULT result = context->QueryInterface(IID_PPV_ARGS(&insertion));
    if (FAILED(result)) {
        Trace("EnsureComposition QueryInsert hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }
    ComPtr<ITfRange> range;
    result = insertion->InsertTextAtSelection(editCookie, TF_IAS_QUERYONLY,
                                               nullptr, 0, &range);
    if (FAILED(result)) {
        Trace("EnsureComposition QueryRange hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }

    ComPtr<ITfContextComposition> compositionContext;
    result = context->QueryInterface(IID_PPV_ARGS(&compositionContext));
    if (FAILED(result)) {
        Trace("EnsureComposition QueryComposition hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }
    if (generation!=inputGeneration_) return E_ABORT;
    ComPtr<ITfComposition> created;
    result = compositionContext->StartComposition(editCookie, range.Get(), this,&created);
    if (generation!=inputGeneration_) { if (created) created->EndComposition(editCookie); return E_ABORT; }
    if (SUCCEEDED(result)) composition_=created;
    Trace("EnsureComposition Start hr=0x%08lX composition=%d",
          static_cast<unsigned long>(result), composition_ != nullptr);
    if (SUCCEEDED(result) && !composition_) return E_ACCESSDENIED;
    if (SUCCEEDED(result)) {
        compositionContext_ = context;
        compositionOwner_=nullptr; compositionOwnerToken_=nullptr;
        const auto owner=GetFocus();
        if (NativeReadingOwner(owner)) {
            if (resumePropertyName_.empty()) resumePropertyName_=L"chichi77.KeyKey.Resume."+
                std::to_wstring(GetCurrentProcessId())+L"."+std::to_wstring(reinterpret_cast<ULONG_PTR>(this));
            static std::atomic<ULONG_PTR> nextOwner{0};
            auto token=reinterpret_cast<HANDLE>(++nextOwner);
            if (SetPropW(owner,resumePropertyName_.c_str(),token)) {
                compositionOwner_=owner; compositionOwnerToken_=token;
                resumeOwners_.erase(std::remove_if(resumeOwners_.begin(),resumeOwners_.end(),[&](const auto& item) {
                    return !IsWindow(item.first) || GetPropW(item.first,resumePropertyName_.c_str())!=item.second;
                }),resumeOwners_.end());
                resumeOwners_.emplace_back(owner,token);
            }
        }
    }
    return result;
}

HRESULT TextService::replaceCompositionText(TfEditCookie editCookie, ITfContext* context,
                                            const std::wstring& text, LONG cursor) {
    const auto generation=inputGeneration_;
    HRESULT result = ensureComposition(editCookie, context);
    if (generation!=inputGeneration_) return E_ABORT;
    if (FAILED(result) || !composition_) return FAILED(result) ? result : E_ACCESSDENIED;
    ComPtr<ITfRange> range;
    result = composition_->GetRange(&range);
    if (generation!=inputGeneration_) return E_ABORT;
    if (FAILED(result)) {
        Trace("ReplaceComposition GetRange hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }
    result = range->SetText(editCookie, 0, text.data(), static_cast<LONG>(text.size()));
    if (generation!=inputGeneration_ || !composition_ || compositionContext_.Get()!=context) return E_ABORT;
    if (FAILED(result)) {
        Trace("ReplaceComposition SetText hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }

    compositionHostText_=text;
    rememberCompositionSelection(editCookie,context);
    if (generation!=inputGeneration_) return E_ABORT;

    if (compositionDisplayAttributeAtom_ != TF_INVALID_GUIDATOM) {
        ComPtr<ITfProperty> property;
        const HRESULT propertyResult = context->GetProperty(GUID_PROP_ATTRIBUTE,
                                                             &property);
        if (generation!=inputGeneration_) return E_ABORT;
        if (SUCCEEDED(propertyResult)) {
            VARIANT value;
            VariantInit(&value);
            value.vt = VT_I4;
            value.lVal = static_cast<LONG>(compositionDisplayAttributeAtom_);
            const HRESULT attributeResult = property->SetValue(editCookie, range.Get(),
                                                               &value);
            if (generation!=inputGeneration_) return E_ABORT;
            Trace("Composition underline hr=0x%08lX",
                  static_cast<unsigned long>(attributeResult));
        }
    }

    ComPtr<ITfRange> selection;
    result = range->Clone(&selection);
    if (FAILED(result)) {
        Trace("ReplaceComposition Clone hr=0x%08lX",
              static_cast<unsigned long>(result));
        return result;
    }
    selection->Collapse(editCookie, TF_ANCHOR_START);
    LONG shifted = 0;
    selection->ShiftEnd(editCookie,
                        std::clamp<LONG>(cursor, 0, static_cast<LONG>(text.size())),
                        &shifted, nullptr);
    selection->Collapse(editCookie, TF_ANCHOR_END);
    if (generation!=inputGeneration_) return E_ABORT;
    TF_SELECTION tfSelection{};
    tfSelection.range = selection.Get();
    tfSelection.style.ase = TF_AE_NONE;
    tfSelection.style.fInterimChar = FALSE;
    result = context->SetSelection(editCookie, 1, &tfSelection);
    if (generation!=inputGeneration_) return E_ABORT;
    if (SUCCEEDED(result)) rememberCompositionSelection(editCookie,context);
    Trace("ReplaceComposition textLen=%zu cursor=%ld selectionHr=0x%08lX",
          text.size(), cursor, static_cast<unsigned long>(result));
    return result;
}

HRESULT TextService::commitText(TfEditCookie editCookie, ITfContext* context,
                                const std::wstring& originalText) {
    const auto text = ConvertOutput(originalText, composition_ && compositionContext_.Get() == context
        ? compositionSimplifiedOutput_ : simplifiedOutput_);
    if (text.empty()) return S_OK;
    if (composition_ && compositionContext_.Get() == context) {
        ComPtr<ITfRange> range;
        HRESULT result = composition_->GetRange(&range);
        if (FAILED(result)) return result;
        result = range->SetText(editCookie, 0, text.data(), static_cast<LONG>(text.size()));
        if (FAILED(result)) return result;

        // SetText does not guarantee that the host moves its selection. Keep
        // the caret explicitly at the end of the committed range before
        // ending the composition; otherwise the next composition can start
        // in front of the character just committed (for example, 囉哈).
        ComPtr<ITfRange> caret;
        result=range->Clone(&caret);
        if (FAILED(result)) return result;
        result = caret->Collapse(editCookie, TF_ANCHOR_END);
        if (FAILED(result)) return result;
        TF_SELECTION selection{};
        selection.range = caret.Get();
        selection.style.ase = TF_AE_NONE;
        selection.style.fInterimChar = FALSE;
        result = context->SetSelection(editCookie, 1, &selection);
        Trace("CommitComposition textLen=%zu selectionHr=0x%08lX", text.size(),
              static_cast<unsigned long>(result));
        if (FAILED(result)) return result;
        return endComposition(editCookie, false);
    }

    ComPtr<ITfInsertAtSelection> insertion;
    HRESULT result = context->QueryInterface(IID_PPV_ARGS(&insertion));
    if (FAILED(result)) return result;
    ComPtr<ITfRange> insertedRange;
    result = insertion->InsertTextAtSelection(editCookie, 0, text.data(),
                                              static_cast<LONG>(text.size()),
                                              &insertedRange);
    if (FAILED(result) || !insertedRange) return result;
    result = insertedRange->Collapse(editCookie, TF_ANCHOR_END);
    if (FAILED(result)) return result;
    TF_SELECTION selection{};
    selection.range = insertedRange.Get();
    selection.style.ase = TF_AE_NONE;
    selection.style.fInterimChar = FALSE;
    return context->SetSelection(editCookie, 1, &selection);
}

HRESULT TextService::endComposition(TfEditCookie editCookie, bool clearText) {
    if (!composition_) return S_OK;
    ComPtr<ITfRange> range;
    if (compositionContext_ && SUCCEEDED(composition_->GetRange(&range)) && range) {
        ComPtr<ITfProperty> property;
        if (SUCCEEDED(compositionContext_->GetProperty(GUID_PROP_ATTRIBUTE,
                                                       &property))) {
            property->Clear(editCookie, range.Get());
        }
    }
    if (clearText) {
        if (range) {
            range->SetText(editCookie, 0, nullptr, 0);
        }
    }
    endingComposition_ = true;
    ComPtr<ITfComposition> completing = composition_;
    const HRESULT result = completing->EndComposition(editCookie);
    endingComposition_ = false;
    if (SUCCEEDED(result)) {
        composition_.Reset();
        compositionContext_.Reset();
        compositionHostSelection_.Reset(); compositionHostText_.clear();
    }
    return result;
}

bool TextService::requestCommitComposition() {
    if (!composition_ && inputQueue_.empty()) {
        clearCandidateWindow(); if (engine_) engine_->reset(); return true;
    }
    auto op=std::make_shared<InputOperation>(); op->kind=InputOperation::Kind::Commit;
    op->context=inputContext();
    if (!op->context || clientId_==TF_CLIENTID_NULL) return false;
    return enqueueInput(op);
}

HRESULT TextService::commitCompositionForModeSwitch(TfEditCookie editCookie,
                                                     ITfContext* context, ITfComposition* expected) {
    if (expected && composition_.Get() != expected) return S_OK;
    HRESULT result = S_OK;
    if (composition_ && compositionContext_.Get() == context) {
        ComPtr<ITfRange> range;
        result = composition_->GetRange(&range);
        if (SUCCEEDED(result)) {
            std::wstring text;
            result = RangeText(range.Get(), editCookie, text);
            if (SUCCEEDED(result)) {
                text = ConvertOutput(text, compositionSimplifiedOutput_);
                if (!text.empty()) result = range->SetText(editCookie, 0, text.data(), static_cast<LONG>(text.size()));
            }
            ComPtr<ITfRange> caret;
            if (SUCCEEDED(result)) result = range->Clone(&caret);
            if (SUCCEEDED(result)) result = caret->Collapse(editCookie, TF_ANCHOR_END);
            if (SUCCEEDED(result)) {
                TF_SELECTION selection{};
                selection.range = caret.Get();
                selection.style.ase = TF_AE_NONE;
                selection.style.fInterimChar = FALSE;
                result = context->SetSelection(editCookie, 1, &selection);
            }
            if (SUCCEEDED(result)) result = endComposition(editCookie, false);
        }
    }
    if (SUCCEEDED(result)) {
        clearCandidateWindow();
        if (engine_) engine_->reset();
    }
    Trace("ModeCommit complete hr=0x%08lX",
          static_cast<unsigned long>(result));
    return result;
}

HRESULT TextService::terminateComposition(TfEditCookie editCookie) {
    clearCandidateWindow();
    if (engine_) engine_->reset();
    return endComposition(editCookie, true);
}

void TextService::abandonComposition() {
    clearCandidateWindow();
    if (engine_) engine_->reset();

    ComPtr<ITfComposition> oldComposition = composition_;
    ComPtr<ITfContext> oldContext = compositionContext_;
    composition_.Reset();
    compositionContext_.Reset();
    compositionHostSelection_.Reset(); compositionHostText_.clear();

    if (!oldComposition || !oldContext || clientId_ == TF_CLIENTID_NULL) return;
    auto* session = new (std::nothrow) TerminateEditSession(oldComposition.Get(), compositionSimplifiedOutput_);
    if (!session) return;
    HRESULT editResult = E_FAIL;
    oldContext->RequestEditSession(
        clientId_, session, TF_ES_ASYNCDONTCARE | TF_ES_READWRITE, &editResult);
    session->Release();
}

HRESULT TextService::updateComposition(TfEditCookie editCookie, ITfContext* context,
                                       const EngineResult& result) {
    HRESULT status = commitText(editCookie, context, result.committedText);
    if (FAILED(status)) return status;

    if (!result.compositionText.empty()) {
        status = replaceCompositionText(editCookie, context, result.compositionText,
                                        result.compositionCursor);
        if (FAILED(status)) return status;
    } else if (composition_ && result.committedText.empty()) {
        status = endComposition(editCookie, true);
        if (FAILED(status)) return status;
    }
    updateCandidateWindow(editCookie, context, result);
    return S_OK;
}

HRESULT TextService::retryInputResult(TfEditCookie cookie,ITfContext* context) {
    if (!retainedInputResult_) return S_OK;
    if (retainedInputContext_.Get()!=context) return E_ABORT;
    // Host writes may reenter a focus/cancellation sink. Keep the result alive
    // locally and stop before publishing stages or using a retired composition.
    const auto result=*retainedInputResult_;
    const auto generation=inputGeneration_;
    const auto current=[&] {
        return generation==inputGeneration_ && retainedInputResult_ && retainedInputContext_.Get()==context;
    };
    HRESULT status=S_OK;
    if (!retainedCommitWritten_) {
        retainedCommitNeedsEnd_=composition_ && compositionContext_.Get()==context && !result.committedText.empty();
        if (!result.committedText.empty()) {
            const auto text=ConvertOutput(result.committedText,retainedCommitNeedsEnd_ ? compositionSimplifiedOutput_ : simplifiedOutput_);
            if (retainedCommitNeedsEnd_) {
                status=composition_->GetRange(&retainedCommitRange_);
                const auto range=retainedCommitRange_;
                if (!current()) return E_ABORT;
                if (SUCCEEDED(status)) status=range->SetText(cookie,0,text.data(),static_cast<LONG>(text.size()));
            } else {
                ComPtr<ITfInsertAtSelection> insertion;
                status=context->QueryInterface(IID_PPV_ARGS(&insertion));
                if (!current()) return E_ABORT;
                if (SUCCEEDED(status)) status=insertion->InsertTextAtSelection(cookie,0,text.data(),static_cast<LONG>(text.size()),&retainedCommitRange_);
            }
            if (!current()) return E_ABORT;
            if (FAILED(status)) return status;
        }
        if (retainedCommitNeedsEnd_) {
            compositionHostText_=ConvertOutput(result.committedText,compositionSimplifiedOutput_);
            rememberCompositionSelection(cookie,context);
            if (!current()) return E_ABORT;
        }
        // Persist immediately after the write, before Clone/Collapse/selection.
        // A host may accept insertion yet reject the following caret operation.
        retainedCommitWritten_=true;
    }
    if (!result.committedText.empty()) {
        if (!retainedCommitCaretSet_) {
            if (!retainedCommitRange_) return E_UNEXPECTED;
            ComPtr<ITfRange> caret; status=retainedCommitRange_->Clone(&caret);
            if (SUCCEEDED(status)) status=caret->Collapse(cookie,TF_ANCHOR_END);
            if (SUCCEEDED(status)) {
                TF_SELECTION selection{}; selection.range=caret.Get(); selection.style.ase=TF_AE_NONE;
                if (!current()) return E_ABORT;
                status=context->SetSelection(cookie,1,&selection);
            }
            if (!current()) return E_ABORT;
            if (FAILED(status)) return status;
            retainedCommitCaretSet_=true;
            if (retainedCommitNeedsEnd_) rememberCompositionSelection(cookie,context);
            if (!current()) return E_ABORT;
        }
        if (retainedCommitNeedsEnd_) {
            status=endComposition(cookie,false); if (FAILED(status)) return status;
            if (!current()) return E_ABORT;
            retainedCommitNeedsEnd_=false;
        }
    }
    if (!result.compositionText.empty()) {
        status=replaceCompositionText(cookie,context,result.compositionText,result.compositionCursor);
    } else if (composition_ && result.committedText.empty()) status=endComposition(cookie,true);
    if (!current()) return E_ABORT;
    if (FAILED(status)) return status;
    updateCandidateWindow(cookie,context,result);
    retainedInputResult_.reset(); retainedInputContext_.Reset(); retainedCommitWritten_=false;
    retainedCommitRange_.Reset(); retainedCommitCaretSet_=false; retainedCommitNeedsEnd_=false;
    return S_OK;
}

void TextService::hideCandidateUi() {
    ++candidateGeneration_;
    pendingLayoutGeneration_ = 0;
    candidateWindow_.hide();
}
void TextService::clearCandidateWindow() {
    hideCandidateUi();
    candidateActive_ = false;
    candidateAnchor_.Reset();
    candidateContext_.Reset();
    layoutCandidates_.clear();
}
void TextService::cancelCandidateLayout(ITfContext* context,unsigned long long generation) {
    if (pendingLayoutGeneration_==generation && candidateGeneration_==generation && candidateContext_.Get()==context)
        pendingLayoutGeneration_=0;
}

void TextService::updateCandidateWindow(TfEditCookie editCookie, ITfContext* context,
                                        const EngineResult& result) {
    if (!result.candidatesVisible || result.candidates.empty()) {
        clearCandidateWindow();
        return;
    }
    ++candidateGeneration_;
    pendingLayoutGeneration_ = 0;
    candidateAnchor_.Reset();

    candidateContext_ = context;
    layoutCandidates_ = result.candidates;
    layoutHighlightedCandidate_ = result.highlightedCandidate;
    // Candidate activity is an engine state, even while the host has no layout.
    candidateActive_ = true;
    if (!composition_) {
        TF_SELECTION selection{};
        ULONG fetched = 0;
        if (FAILED(context->GetSelection(editCookie, TF_DEFAULT_SELECTION, 1,
                                         &selection, &fetched)) || !fetched) {
            clearCandidateWindow();
            return;
        }
        candidateAnchor_.Attach(selection.range);
        candidateAnchor_->Collapse(editCookie, TF_ANCHOR_END);
    }
    refreshCandidateLayout(editCookie, context, candidateGeneration_);
}

HRESULT TextService::refreshCandidateLayout(TfEditCookie editCookie, ITfContext* context,
                                             unsigned long long generation) {
    // A queued layout callback must not resurrect candidates after Esc, a new
    // key, focus loss, a mode switch, or deactivation.
    if (generation != candidateGeneration_ || candidateContext_.Get() != context ||
        !candidateActive_) return S_OK;
    if (pendingLayoutGeneration_ == generation) pendingLayoutGeneration_ = 0;
    if (!isFocusedContext(context) || !IsInputContextEnabled(context)) {
        candidateWindow_.hide(); return S_OK;
    }
    ComPtr<ITfRange> range;
    if (composition_ && compositionContext_.Get() == context) composition_->GetRange(&range);
    if (!range) range = candidateAnchor_;
    if (!range) return S_OK;

    ComPtr<ITfContextView> view;
    HRESULT status = context->GetActiveView(&view);
    RECT textRect{};
    BOOL clipped = FALSE;
    HWND owner = nullptr;
    if (SUCCEEDED(status)) status = view->GetTextExt(editCookie, range.Get(), &textRect, &clipped);
    if (SUCCEEDED(status)) owner = ResolvePopupOwner(context);
    if (FAILED(status) || !owner || textRect.bottom <= textRect.top || textRect.right < textRect.left) {
        // TS_E_NOLAYOUT is transient. Keep the candidates and wait for the
        // host's ITfTextLayoutSink notification instead of requiring a key.
        candidateWindow_.hide();
        Trace("Candidate layout deferred hr=0x%08lX generation=%llu",
              static_cast<unsigned long>(status), generation);
        return S_OK;
    }
    candidateWindow_.show(owner, textRect, layoutCandidates_, layoutHighlightedCandidate_);
    Trace("Candidate active=1 count=%zu generation=%llu", layoutCandidates_.size(), generation);
    return S_OK;
}

STDMETHODIMP TextService::OnLayoutChange(ITfContext* context, TfLayoutCode code,
                                         ITfContextView*) {
    if (code == TF_LC_DESTROY && context == candidateContext_.Get()) { hideCandidateUi(); return S_OK; }
    if (code != TF_LC_CHANGE || !context || context != candidateContext_.Get() ||
        !isFocusedContext(context) || !IsInputContextEnabled(context) ||
        !candidateActive_ || clientId_ == TF_CLIENTID_NULL ||
        pendingLayoutGeneration_ == candidateGeneration_) return S_OK;
    const auto generation = candidateGeneration_;
    auto* session = new (std::nothrow) CandidateLayoutEditSession(this, context, generation);
    if (!session) return E_OUTOFMEMORY;
    pendingLayoutGeneration_ = generation;
    HRESULT editResult = E_FAIL;
    const HRESULT request = context->RequestEditSession(
        clientId_, session, TF_ES_ASYNC | TF_ES_READ, &editResult);
    session->Release();
    if ((FAILED(request) || FAILED(editResult)) && pendingLayoutGeneration_ == generation)
        pendingLayoutGeneration_ = 0;
    Trace("Candidate layout request=0x%08lX edit=0x%08lX generation=%llu",
          static_cast<unsigned long>(request), static_cast<unsigned long>(editResult), generation);
    return S_OK;
}

bool TextService::selectionMatchesTrackedState(TfEditCookie editCookie,
                                               ITfContext* context) const {
    if (!context) return false;

    TF_SELECTION selection{};
    ULONG fetched = 0;
    if (FAILED(context->GetSelection(editCookie, TF_DEFAULT_SELECTION, 1,
                                     &selection, &fetched)) || !fetched) {
        return false;
    }
    ComPtr<ITfRange> selected;
    selected.Attach(selection.range);
    BOOL empty = FALSE;
    if (FAILED(selected->IsEmpty(editCookie, &empty)) || !empty) return false;

    ComPtr<ITfRange> tracked;
    bool allowsPositionInsideRange = false;
    if (composition_ && compositionContext_.Get() == context) {
        if (FAILED(composition_->GetRange(&tracked)) || !tracked) return false;
        allowsPositionInsideRange = true;
    } else if (candidateActive_ && candidateAnchor_) {
        tracked = candidateAnchor_;
    } else {
        return true;
    }

    LONG comparedWithStart = 0;
    LONG comparedWithEnd = 0;
    if (FAILED(selected->CompareStart(editCookie, tracked.Get(), TF_ANCHOR_START,
                                      &comparedWithStart)) ||
        FAILED(selected->CompareStart(editCookie, tracked.Get(), TF_ANCHOR_END,
                                      &comparedWithEnd))) {
        return false;
    }
    if (allowsPositionInsideRange) {
        return comparedWithStart >= 0 && comparedWithEnd <= 0;
    }
    return comparedWithStart == 0;
}

STDMETHODIMP TextService::OnEndEdit(ITfContext* context, TfEditCookie editCookie,
                                    ITfEditRecord* editRecord) {
    if (!context || !editRecord || editingInput_ ||
        (!composition_ && !candidateActive_ && inputQueue_.empty())) {
        return S_OK;
    }

    BOOL selectionChanged = FALSE;
    if (FAILED(editRecord->GetSelectionStatus(&selectionChanged)) ||
        !selectionChanged) {
        return S_OK;
    }
    if (!composition_ && !candidateActive_ && !inputQueue_.empty()) {
        // Before the first deferred composition exists, a host caret move is
        // still a different insertion target even within the same context.
        cancelInput(); return S_OK;
    }
    if (!selectionMatchesTrackedState(editCookie, context)) {
        Trace("Selection left active input state; abandoning composition");
        cancelInput(); abandonComposition();
    }
    return S_OK;
}

STDMETHODIMP TextService::OnCompositionTerminated(TfEditCookie editCookie,
                                                   ITfComposition* composition) {
    if (composition_.Get() == composition) {
        const auto generation=inputGeneration_;
        if (!endingComposition_) suspendComposition(false);
        if (generation!=inputGeneration_ || composition_.Get()!=composition) return S_OK;
        if (!endingComposition_ && compositionSimplifiedOutput_) {
            ComPtr<ITfRange> range;
            if (SUCCEEDED(composition->GetRange(&range))) {
                std::wstring text;
                if (SUCCEEDED(RangeText(range.Get(), editCookie, text))) {
                    text = ConvertOutput(text, true);
                    if (!text.empty()) range->SetText(editCookie, 0, text.data(), static_cast<LONG>(text.size()));
                }
            }
        }
        composition_.Reset();
        compositionContext_.Reset();
        compositionHostSelection_.Reset(); compositionHostText_.clear();
        if (!endingComposition_) {
            cancelInput();
            clearCandidateWindow();
            if (engine_) engine_->reset();
        }
    }
    return S_OK;
}

STDMETHODIMP TextService::OnInitDocumentMgr(ITfDocumentMgr*) { return S_OK; }
STDMETHODIMP TextService::OnUninitDocumentMgr(ITfDocumentMgr* documentManager) {
    invalidateSymbolTarget();
    auto context=inputContext(); ComPtr<ITfDocumentMgr> owner;
    if (context && SUCCEEDED(context->GetDocumentMgr(&owner)) && owner.Get()==documentManager) {
        cancelInput(); abandonComposition(); unadviseTextEditSink();
    }
    return S_OK;
}
STDMETHODIMP TextService::OnSetFocus(ITfDocumentMgr* focused,ITfDocumentMgr*) {
    resetShiftGesture();
    invalidateSymbolTarget(); ComPtr<ITfContext> context;
    if (focused) focused->GetTop(&context);
    if (candidateEscapeContext_.Get() != context.Get()) candidateEscapeContext_.Reset();
    observeSuspendedFocus(context.Get());
    auto previous=inputContext();
    if (previous && previous.Get()!=context.Get()) { suspendComposition(true); cancelInput(); abandonComposition(); }
    adviseTextEditSink(context.Get());
    if (focused) syncInputMethod();
    return S_OK;
}
STDMETHODIMP TextService::OnPushContext(ITfContext* context) {
    resetShiftGesture();
    if (candidateEscapeContext_.Get() != context) candidateEscapeContext_.Reset();
    invalidateSymbolTarget(); auto previous=inputContext();
    if (previous && previous.Get()!=context) { cancelInput(); abandonComposition(); }
    adviseTextEditSink(context); return S_OK;
}
STDMETHODIMP TextService::OnPopContext(ITfContext* context) {
    resetShiftGesture();
    if (candidateEscapeContext_.Get() == context) candidateEscapeContext_.Reset();
    invalidateSymbolTarget();
    if (inputContext().Get()==context) { cancelInput(); abandonComposition(); }
    if (textEditContext_.Get()==context) {
        unadviseTextEditSink(); ComPtr<ITfDocumentMgr> focused; ComPtr<ITfContext> top;
        if (threadManager_ && SUCCEEDED(threadManager_->GetFocus(&focused)) && focused &&
            SUCCEEDED(focused->GetTop(&top)) && top.Get()!=context) adviseTextEditSink(top.Get());
    }
    return S_OK;
}

HRESULT TextService::reconcileHostMode(bool chinese,bool fromConversion) {
    const auto checked=[&](HRESULT result) {
        if (FAILED(result)) scheduleModeRecovery(chinese,fullWidthMode_);
        return result;
    };
    ComPtr<ITfCompartmentMgr> manager;
    ComPtr<ITfCompartment> other;
    auto result=threadManager_.As(&manager);
    if (FAILED(result)) return checked(result);
    result=manager->GetCompartment(fromConversion ? GUID_COMPARTMENT_KEYBOARD_OPENCLOSE :
        GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION,&other);
    if (FAILED(result)) return checked(result);
    VARIANT value{};
    result=other->GetValue(&value);
    if (FAILED(result)) { VariantClear(&value); return checked(result); }
    if (value.vt!=VT_I4 && value.vt!=VT_EMPTY) { VariantClear(&value); return checked(E_INVALIDARG); }
    const bool valid=value.vt==VT_I4;
    LONG previous=valid ? value.lVal : 0;
    VariantClear(&value);
    const LONG next=fromConversion ? (chinese ? 1 : 0) :
        (chinese ? previous|TF_CONVERSIONMODE_NATIVE : previous&~static_cast<LONG>(TF_CONVERSIONMODE_NATIVE));
    if (valid && previous==next) return S_OK;
    value.vt=VT_I4; value.lVal=next;
    updatingModeCompartments_=true;
    result=other->SetValue(clientId_,&value);
    updatingModeCompartments_=false;
    if (FAILED(result)) Trace("Host mode reconcile failed hr=0x%08lX",static_cast<unsigned long>(result));
    return checked(result);
}

void TextService::observeInputMode(bool chinese,bool fullWidth,bool fromConversion) {
    // A new external notification supersedes our retained recovery target,
    // including when its logical mode already matches the local engine.
    const bool recovering=modeRecoveryPending_ || restoreHostMode_;
    modeRecoveryPending_=false; restoreHostMode_=false;
    lastHostModeFromConversion_=fromConversion;
    if (!recovering && projectedChineseMode()==chinese && projectedWidthMode()==fullWidth) return;
    auto op=std::make_shared<InputOperation>(); op->kind=InputOperation::Kind::Mode;
    op->change=ModeChange::Host; op->enabled=chinese; op->fullWidth=fullWidth;
    op->fromConversion=fromConversion;
    op->context=inputContext();
    if (!composition_ && !retainedInputResult_ && inputQueue_.empty()) op->context.Reset();
    enqueueInput(op);
}

HRESULT TextService::resyncCancelledHostMode() {
    ComPtr<ITfCompartmentMgr> manager;
    auto result=threadManager_.As(&manager);
    if (FAILED(result)) return result;
    ComPtr<ITfCompartment> open,conversion;
    result=manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,&open);
    if (FAILED(result)) return result;
    result=manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION,&conversion);
    if (FAILED(result)) return result;
    VARIANT openValue{},conversionValue{};
    result=open->GetValue(&openValue);
    if (SUCCEEDED(result)) result=conversion->GetValue(&conversionValue);
    const bool hasOpen=openValue.vt==VT_I4,hasConversion=conversionValue.vt==VT_I4;
    const bool fromConversion=hasConversion && (lastHostModeFromConversion_ || !hasOpen);
    const bool chinese=fromConversion ? (conversionValue.lVal & TF_CONVERSIONMODE_NATIVE)!=0 : openValue.lVal!=0;
    const bool width=hasConversion ? (conversionValue.lVal & TF_CONVERSIONMODE_FULLSHAPE)!=0 : fullWidthMode_;
    VariantClear(&openValue); VariantClear(&conversionValue);
    // Leave the latch set on a read failure; the next focus/key can retry.
    if (FAILED(result)) { Trace("Canceled host mode read failed hr=0x%08lX",static_cast<unsigned long>(result)); return result; }
    resyncHostMode_=false;
    if (!hasOpen && !hasConversion) return S_FALSE;
    chineseMode_=chinese; fullWidthMode_=width;
    resetShiftGesture(); refreshLangBar();
    return reconcileHostMode(chinese,fromConversion);
}

STDMETHODIMP TextService::OnChange(REFGUID guid) {
    if (!threadManager_) return S_OK;
    // The two synchronous writes represent one mode change. Don't let the
    // first notification read the second compartment's previous value.
    if (updatingModeCompartments_) return S_OK;

    const bool previousNotification=inModeNotification_;
    inModeNotification_=true;
    if (guid == GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION) {
        ComPtr<ITfCompartmentMgr> manager;
        ComPtr<ITfCompartment> compartment;
        VARIANT value;
        VariantInit(&value);
        if (SUCCEEDED(threadManager_.As(&manager)) &&
            SUCCEEDED(manager->GetCompartment(
                GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION, &compartment)) &&
            SUCCEEDED(compartment->GetValue(&value)) && value.vt == VT_I4) {
            const bool full=(value.lVal & static_cast<LONG>(TF_CONVERSIONMODE_FULLSHAPE))!=0;
            const bool enabled = (value.lVal & static_cast<LONG>(TF_CONVERSIONMODE_NATIVE)) != 0;
            observeInputMode(enabled,full,true);
            Trace("InputWidth changed full=%d", fullWidthMode_);
        }
        VariantClear(&value);
        inModeNotification_=previousNotification;
        return S_OK;
    }

    if (guid != GUID_COMPARTMENT_KEYBOARD_OPENCLOSE) { inModeNotification_=previousNotification; return S_OK; }

    ComPtr<ITfCompartmentMgr> manager;
    ComPtr<ITfCompartment> compartment;
    VARIANT value;
    VariantInit(&value);
    if (SUCCEEDED(threadManager_.As(&manager)) &&
        SUCCEEDED(manager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,
                                         &compartment)) &&
        SUCCEEDED(compartment->GetValue(&value)) && value.vt == VT_I4) {
        const bool enabled = value.lVal != 0;
        observeInputMode(enabled,projectedWidthMode(),false);
        Trace("InputMode changed chinese=%d", chineseMode_);
    }
    VariantClear(&value);
    inModeNotification_=previousNotification;
    return S_OK;
}

STDMETHODIMP TextService::EnumDisplayAttributeInfo(
    IEnumTfDisplayAttributeInfo** items) {
    if (!items) return E_INVALIDARG;
    *items = new (std::nothrow) CompositionDisplayAttributeEnum();
    return *items ? S_OK : E_OUTOFMEMORY;
}

STDMETHODIMP TextService::GetDisplayAttributeInfo(
    REFGUID guid, ITfDisplayAttributeInfo** info) {
    if (!info) return E_INVALIDARG;
    *info = nullptr;
    if (guid != kCompositionDisplayAttributeGuid) return E_INVALIDARG;
    *info = new (std::nothrow) CompositionDisplayAttributeInfo();
    return *info ? S_OK : E_OUTOFMEMORY;
}

STDMETHODIMP TextService::GetType(GUID* guid) {
    if (!guid) return E_INVALIDARG;
    *guid = kTextServiceClsid;
    return S_OK;
}

STDMETHODIMP TextService::GetDescription(BSTR* description) {
    if (!description) return E_INVALIDARG;
    *description = SysAllocString(kTextServiceDescription);
    return *description ? S_OK : E_OUTOFMEMORY;
}

STDMETHODIMP TextService::GetFunction(REFGUID guid, REFIID iid,
                                      IUnknown** object) {
    if (!object) return E_INVALIDARG;
    *object = nullptr;
    if (guid != GUID_NULL || iid != IID_ITfFnConfigure) return E_NOINTERFACE;
    return QueryInterface(iid, reinterpret_cast<void**>(object));
}

STDMETHODIMP TextService::GetDisplayName(BSTR* name) {
    if (!name) return E_INVALIDARG;
    *name = SysAllocString(L"琦琦輸入法設定");
    return *name ? S_OK : E_OUTOFMEMORY;
}

HRESULT TextService::openSettings(HWND parent) const {
    // A text host can keep an older DLL loaded after a side-by-side upgrade.
    // Resolve the active installation first so its settings app still opens.
    wchar_t installedDirectory[32768]{};
    DWORD installedDirectoryBytes = sizeof(installedDirectory);
    if (RegGetValueW(
            HKEY_LOCAL_MACHINE,
            L"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\chichi77KeyKey",
            L"VersionLocation", RRF_RT_REG_SZ | RRF_SUBKEY_WOW6464KEY, nullptr,
            installedDirectory, &installedDirectoryBytes) == ERROR_SUCCESS &&
        installedDirectory[0]) {
        std::wstring installedPath = installedDirectory;
        if (installedPath.back() != L'\\' && installedPath.back() != L'/')
            installedPath += L'\\';
        installedPath += L"KeyKeySettings.exe";
        const DWORD attributes = GetFileAttributesW(installedPath.c_str());
        if (attributes != INVALID_FILE_ATTRIBUTES &&
            !(attributes & FILE_ATTRIBUTE_DIRECTORY)) {
            const HINSTANCE launched = ShellExecuteW(
                parent, L"open", installedPath.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
            const INT_PTR code = reinterpret_cast<INT_PTR>(launched);
            return code > 32 ? S_OK : HRESULT_FROM_WIN32(static_cast<DWORD>(code));
        }
    }

    // A development DLL can be registered without an installer entry.
    std::wstring modulePath(32768, L'\0');
    const DWORD length = GetModuleFileNameW(g_module, modulePath.data(),
                                            static_cast<DWORD>(modulePath.size()));
    if (!length || length >= modulePath.size()) return HRESULT_FROM_WIN32(GetLastError());
    modulePath.resize(length);
    const size_t separator = modulePath.find_last_of(L"\\/");
    if (separator == std::wstring::npos) return E_UNEXPECTED;
    modulePath.resize(separator + 1);
    modulePath += L"KeyKeySettings.exe";

    const HINSTANCE launched = ShellExecuteW(parent, L"open", modulePath.c_str(),
                                             nullptr, nullptr, SW_SHOWNORMAL);
    const INT_PTR code = reinterpret_cast<INT_PTR>(launched);
    return code > 32 ? S_OK : HRESULT_FROM_WIN32(static_cast<DWORD>(code));
}

STDMETHODIMP TextService::Show(HWND parent, LANGID language, REFGUID profile) {
    UNREFERENCED_PARAMETER(language);
    UNREFERENCED_PARAMETER(profile);
    return openSettings(parent);
}

}  // namespace KeyKey::WindowsTsf
