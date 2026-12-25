// Isolated COM behavioral tests; these do not activate/install the input method.
#include "TextService.h"
#include <SymbolResources.generated.h>
#include "ModuleState.h"
#include <textstor.h>
#include <algorithm>
#include <iostream>
#include <memory>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string_view>
#include <vector>
#include <deque>
#include <functional>
#include <thread>
#include <dwmapi.h>
#include "InputMethods.h"
#include "FrontendSettings.h"
#include "GuanyinmaWindowsUserData.h"
#include "Mandarin.h"
#include "sqlite3.h"
#include "TsfCompartmentTestSupport.h"
#include "InputModeState.h"
#include "Guids.h"
#include "PVPropertyList.h"
namespace KeyKey::WindowsTsf {
HMODULE g_module = nullptr;
std::atomic<long> g_objectCount{0}, g_serverLocks{0};
struct TextServiceTestAccess {
    static void preserveSymbols(TextService& s) { s.keyEventSinkAdvised_=true; s.preserveSymbolShortcut(); }
    static void unpreserveSymbols(TextService& s) { s.unpreserveSymbolShortcut(); }
    static bool symbolsVisible(TextService& s) { return s.symbolPanel_.visible(); }
    static unsigned long symbolGeneration(TextService& s) { return s.symbolGeneration_; }
    static void closeSymbols(TextService& s) { s.closeSymbols(); }
    static bool routeSymbol(TextService& s,const std::wstring& text) { return s.routeSymbol(text); }
    static HWND symbolDispatch(TextService& s) { return s.symbolDispatchWindow_; }
    static ULONGLONG shiftStart(TextService& s) { return s.shiftPressedAt_; }
    static void shiftStart(TextService& s, ULONGLONG time) { s.shiftPressedAt_ = time; }
    static bool shiftReady(TextService& s, ITfContext* context, UINT side, ULONGLONG time) {
        return s.shiftGestureReady(context, side, time);
    }
    static bool chinese(TextService& s) { return s.chineseMode_; }
    static void fresh(TextService& s) { s.composition_.Reset(); s.compositionContext_.Reset(); }
    static size_t queued(TextService& s) { return s.inputQueue_.size(); }
    static void manager(TextService& s,ITfThreadMgr* manager) {
        s.threadManager_=manager; s.sharedInputMethod_.connect(manager);
    }
    static void tableSettings(TextService& s,bool immersive) {
        s.immersiveMode_=immersive;
        s.sharedCangjieSettings_.connect(s.threadManager_.Get());
        s.sharedSimplexSettings_.connect(s.threadManager_.Get(),TableSettingsGuid(true));
    }
    static bool symbol(TextService& s,ITfContext* context,const std::wstring& text) {
        s.symbolContext_=context; return s.requestSymbol(context,text,s.symbolGeneration_);
    }
    static void start(TextService& s,const std::string& method,bool chinese=true,bool full=false) {
        s.clientId_=1; s.effectiveInputMethod_=method; s.effectiveSettingsSignature_=EngineSettingsSignature(method);
        s.lastLocalInputMethod_=method;
        s.engine_=KeyKeyEngineSession::CreateControlled(method); s.chineseMode_=chinese; s.fullWidthMode_=full;
    }
    static bool key(TextService& s,ITfContext* c,const KeyEvent& event) { return s.requestKey(c,event); }
    static bool wants(TextService& s,const KeyEvent& event) { return s.isPotentialKey(event); }
    static bool engineComposition(TextService& s) { return s.engine_ && s.engine_->hasComposition(); }
    static bool guanyinma(TextService& s) { return s.engine_ && s.engine_->usesGuanyinma(); }
    static const void* engine(TextService& s) { return s.engine_.get(); }
    static bool recovery(TextService& s) { return s.modeRecoveryPending_; }
    static bool pending(TextService& s) { return s.pendingModeCommit_; }
    static bool retained(TextService& s) { return bool(s.retainedInputResult_); }
    static void cancel(TextService& s) { s.cancelInput(); }
    static void state(TextService& s, ITfContext* c, ITfComposition* composition,
                      bool snapshot, bool next = true) {
        s.composition_ = composition; s.compositionContext_ = c;
        s.compositionSimplifiedOutput_ = snapshot; s.simplifiedOutput_ = next;
        s.clientId_ = 1; s.fullWidthMode_ = true;
    }
    static HRESULT commit(TextService& s, ITfContext* c, const std::wstring& text) {
        return s.commitText(1,c,text);
    }
    static HRESULT update(TextService& s, ITfContext* c, const EngineResult& r) {
        return s.updateComposition(1,c,r);
    }
    static bool request(TextService& s) { return s.requestCommitComposition(); }
    static void abandon(TextService& s) { s.abandonComposition(); }
    static ITfComposition* composition(TextService& s) { return s.composition_.Get(); }
    static void candidates(TextService& s, ITfContext* c, const EngineResult& r) {
        s.updateCandidateWindow(1,c,r);
    }
    static bool candidateActive(TextService& s) { return s.candidateActive_; }
    static bool candidateVisible(TextService& s) {
        return s.candidateWindow_.window_ && IsWindowVisible(s.candidateWindow_.window_);
    }
    static HRESULT track(TextService& s, ITfContext* c) { return s.adviseTextEditSink(c); }
    static HRESULT modes(TextService& s) { return s.adviseInputModeSink(); }
    static void unmodes(TextService& s) { s.unadviseInputModeSink(); }
    static void pump(TextService& s) { s.pumpInput(); }
    static HWND candidateOwner(TextService& s) { return GetWindow(s.candidateWindow_.window_,GW_OWNER); }
    static void untrack(TextService& s) { s.unadviseTextEditSink(); }
};
}
using namespace KeyKey::WindowsTsf;
using Microsoft::WRL::ComPtr;
void Check(bool value, const char* message) { if (!value) throw std::runtime_error(message); }
void Success(HRESULT value, const char* message) { Check(SUCCEEDED(value),message); }
struct Document {
    std::wstring text;
    LONG caret = 0;
    std::vector<std::wstring> writes, insertions;
    bool failWrite = false;
    bool failSelection = false;
    int failReadAfter = -1, reads = 0;
    int malformedReadAt = -1;
    ULONG malformedCount = 1025;
    std::function<void()> afterWrite;
};
class Range final : public ITfRange {
public:
    Range(std::shared_ptr<Document> d, LONG first, LONG last) : document(std::move(d)), start(first), end(last) {}
    STDMETHODIMP QueryInterface(REFIID iid, void** result) override {
        if (!result) return E_POINTER; *result = nullptr;
        if (iid != IID_IUnknown && iid != IID_ITfRange) return E_NOINTERFACE;
        *result = static_cast<ITfRange*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references; }
    STDMETHODIMP_(ULONG) Release() override { auto count = --references; if (!count) delete this; return count; }
    STDMETHODIMP GetText(TfEditCookie, DWORD flags, WCHAR* buffer, ULONG capacity, ULONG* count) override {
        if (document->reads++ == document->failReadAfter) { *count=0; return E_FAIL; }
        *count = std::min<ULONG>(capacity, static_cast<ULONG>(end-start));
        std::copy_n(document->text.data()+start,*count,buffer);
        if (flags & TF_TF_MOVESTART) start += *count;
        // Copy only legal bytes, then simulate a host violating the count contract.
        if (document->reads - 1 == document->malformedReadAt) *count = document->malformedCount;
        return S_OK;
    }
    STDMETHODIMP SetText(TfEditCookie, DWORD, const WCHAR* text, LONG count) override {
        if (document->failWrite) return E_FAIL;
        std::wstring replacement = text ? std::wstring(text,count) : L"";
        document->text.replace(start,end-start,replacement); end = start+count;
        document->writes.push_back(replacement);
        auto callback=std::move(document->afterWrite); if (callback) callback();
        return S_OK;
    }
    STDMETHODIMP Clone(ITfRange** copy) override { *copy = new Range(document,start,end); return S_OK; }
    STDMETHODIMP Collapse(TfEditCookie, TfAnchor anchor) override {
        if (anchor == TF_ANCHOR_END) start = end; else end = start; return S_OK;
    }
    STDMETHODIMP ShiftStart(TfEditCookie, LONG requested, LONG* shifted, const TF_HALTCOND*) override {
        LONG next = std::clamp<LONG>(start+requested,0,end); *shifted = next-start; start = next; return S_OK;
    }
    STDMETHODIMP ShiftEnd(TfEditCookie, LONG requested, LONG* shifted, const TF_HALTCOND*) override {
        LONG next = std::clamp<LONG>(end+requested,start,static_cast<LONG>(document->text.size()));
        *shifted = next-end; end = next; return S_OK;
    }
    STDMETHODIMP GetFormattedText(TfEditCookie,IDataObject**) override { return E_NOTIMPL; }
    STDMETHODIMP GetEmbedded(TfEditCookie,REFGUID,REFIID,IUnknown**) override { return E_NOTIMPL; }
    STDMETHODIMP InsertEmbedded(TfEditCookie,DWORD,IDataObject*) override { return E_NOTIMPL; }
    STDMETHODIMP ShiftStartToRange(TfEditCookie,ITfRange*,TfAnchor) override { return E_NOTIMPL; }
    STDMETHODIMP ShiftEndToRange(TfEditCookie,ITfRange* other,TfAnchor anchor) override {
        auto* range=static_cast<Range*>(other);
        end=anchor==TF_ANCHOR_START ? range->start : range->end;
        if (end<start) start=end;
        return S_OK;
    }
    STDMETHODIMP ShiftStartRegion(TfEditCookie,TfShiftDir,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP ShiftEndRegion(TfEditCookie,TfShiftDir,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP IsEmpty(TfEditCookie,BOOL* empty) override { *empty = start == end; return S_OK; }
    STDMETHODIMP IsEqualStart(TfEditCookie,ITfRange*,TfAnchor,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP IsEqualEnd(TfEditCookie,ITfRange*,TfAnchor,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP CompareStart(TfEditCookie,ITfRange* other,TfAnchor anchor,LONG* result) override {
        auto* range=static_cast<Range*>(other); *result=start-(anchor==TF_ANCHOR_START ? range->start : range->end); return S_OK;
    }
    STDMETHODIMP CompareEnd(TfEditCookie,ITfRange* other,TfAnchor anchor,LONG* result) override {
        auto* range=static_cast<Range*>(other); *result=end-(anchor==TF_ANCHOR_START ? range->start : range->end); return S_OK;
    }
    STDMETHODIMP AdjustForInsert(TfEditCookie,ULONG,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP GetGravity(TfGravity*,TfGravity*) override { return E_NOTIMPL; }
    STDMETHODIMP SetGravity(TfEditCookie,TfGravity,TfGravity) override { return E_NOTIMPL; }
    STDMETHODIMP GetContext(ITfContext**) override { return E_NOTIMPL; }
    std::shared_ptr<Document> document;
    LONG start, end;
private: ULONG references = 1;
};
class Composition final : public ITfComposition {
public:
    Composition(ITfRange* range, ITfCompositionSink* sink) : range_(range), sink_(sink) {}
    STDMETHODIMP QueryInterface(REFIID iid, void** result) override {
        if (!result) return E_POINTER; *result = nullptr;
        if (iid != IID_IUnknown && iid != IID_ITfComposition) return E_NOINTERFACE;
        *result = static_cast<ITfComposition*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references; }
    STDMETHODIMP_(ULONG) Release() override { auto count = --references; if (!count) delete this; return count; }
    STDMETHODIMP GetRange(ITfRange** range) override { *range=range_.Get(); (*range)->AddRef(); return S_OK; }
    STDMETHODIMP ShiftStart(TfEditCookie,ITfRange*) override { return E_NOTIMPL; }
    STDMETHODIMP ShiftEnd(TfEditCookie,ITfRange*) override { return E_NOTIMPL; }
    STDMETHODIMP EndComposition(TfEditCookie cookie) override {
        ++ends; if (sink_) sink_->OnCompositionTerminated(cookie,this); return S_OK;
    }
    int ends = 0;
private:
    ULONG references = 1;
    ComPtr<ITfRange> range_;
    ITfCompositionSink* sink_; // Test owner outlives every mock/session.
};
class LayoutView final : public ITfContextView {
public:
    LayoutView() { owner=CreateWindowExW(0,L"STATIC",L"KeyKey layout test",WS_POPUP,0,0,200,100,nullptr,nullptr,g_module,nullptr); }
    STDMETHODIMP QueryInterface(REFIID iid, void** result) override {
        if (!result) return E_POINTER; *result = nullptr;
        if (iid != IID_IUnknown && iid != IID_ITfContextView) return E_NOINTERFACE;
        *result = static_cast<ITfContextView*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references; }
    STDMETHODIMP_(ULONG) Release() override { auto count=--references; if (!count) delete this; return count; }
    STDMETHODIMP GetRangeFromPoint(TfEditCookie,const POINT*,DWORD,ITfRange**) override { return E_NOTIMPL; }
    STDMETHODIMP GetTextExt(TfEditCookie,ITfRange*,RECT* rect,BOOL* clipped) override {
        ++queries; *rect=bounds; *clipped=FALSE; return layoutResult;
    }
    STDMETHODIMP GetScreenExt(RECT*) override { return E_NOTIMPL; }
    STDMETHODIMP GetWnd(HWND* window) override { *window=returnNullOwner ? nullptr : owner; return ownerResult; }
    HWND owner=nullptr;
    HRESULT ownerResult=S_OK;
    bool returnNullOwner=false;
    HRESULT layoutResult = TS_E_NOLAYOUT;
    RECT bounds{100,100,120,120};
    int queries = 0;
private:
    ~LayoutView() { if (owner) DestroyWindow(owner); }
    ULONG references=1;
};
class Context final : public ITfContext, public ITfInsertAtSelection, public ITfContextComposition,
                      public ITfSource {
public:
    explicit Context(std::shared_ptr<Document> d) : document(std::move(d)) { compartments.Attach(new Test::Compartments); }
    STDMETHODIMP QueryInterface(REFIID iid, void** result) override {
        if (!result) return E_POINTER; *result = nullptr;
        if (iid==IID_ITfCompartmentMgr) return compartments->QueryInterface(iid,result);
        if (iid == IID_IUnknown || iid == IID_ITfContext) *result = static_cast<ITfContext*>(this);
        else if (iid == IID_ITfInsertAtSelection) *result = static_cast<ITfInsertAtSelection*>(this);
        else if (iid == IID_ITfContextComposition) *result = static_cast<ITfContextComposition*>(this);
        else if (iid == IID_ITfSource) *result = static_cast<ITfSource*>(this);
        else return E_NOINTERFACE;
        AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references; }
    STDMETHODIMP_(ULONG) Release() override { auto count = --references; if (!count) delete this; return count; }
    STDMETHODIMP RequestEditSession(TfClientId,ITfEditSession* session,DWORD flags,HRESULT* result) override {
        ++requests; lastFlags=flags;
        if (rejectRequest) { *result=E_FAIL; return E_FAIL; }
        if (rejectSync && (flags & TF_ES_SYNC)) { *result=TF_E_SYNCHRONOUS; return TF_E_SYNCHRONOUS; }
        if ((flags & TF_ES_ASYNC) || (queue && !(flags & TF_ES_SYNC))) {
            if (!pending) pending=session; else queued.emplace_back(session);
            *result = TF_S_ASYNC;
        }
        else *result = session->DoEditSession(1);
        return S_OK;
    }
    HRESULT drain() {
        auto session=pending; pending.Reset();
        if (!queued.empty()) { pending=queued.front(); queued.pop_front(); }
        return session ? session->DoEditSession(1) : S_FALSE;
    }
    void drainAll() { for (int i=0;pending && i<500;++i) drain(); Check(!pending,"Mock sessions failed to drain"); }
    STDMETHODIMP SetSelection(TfEditCookie,ULONG count,const TF_SELECTION* selections) override {
        if (document->failSelection) return E_FAIL;
        if (count != 1) return E_INVALIDARG;
        if (reuseSelection) liveSelection=selections[0].range;
        document->caret = static_cast<Range*>(selections[0].range)->end; return S_OK;
    }
    STDMETHODIMP InsertTextAtSelection(TfEditCookie,DWORD flags,const WCHAR* text,LONG count,ITfRange** range) override {
        LONG start = document->caret;
        if (!(flags & TF_IAS_QUERYONLY)) {
            std::wstring insertion = text ? std::wstring(text,count) : L"";
            document->text.insert(start,insertion); document->insertions.push_back(insertion);
        }
        *range = new Range(document,start,start+count); return S_OK;
    }
    STDMETHODIMP StartComposition(TfEditCookie,ITfRange* range,ITfCompositionSink* sink,ITfComposition** composition) override {
        if (rejectComposition) { *composition=nullptr; return S_OK; }
        *composition = new Composition(range,sink);
        auto callback=std::move(afterStart); if (callback) callback(); return S_OK;
    }
    STDMETHODIMP GetProperty(REFGUID,ITfProperty** property) override { *property=nullptr; return E_NOINTERFACE; }
    STDMETHODIMP InWriteSession(TfClientId,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP GetSelection(TfEditCookie,ULONG,ULONG,TF_SELECTION* selection,ULONG* fetched) override {
        auto callback=std::move(afterReadSelection); if (callback) callback();
        if (reuseSelection && liveSelection) {
            auto* range=static_cast<Range*>(liveSelection.Get()); range->start=range->end=document->caret;
            selection->range=liveSelection.Get(); selection->range->AddRef(); *fetched=1; return S_OK;
        }
        selection->range=new Range(document,document->caret,document->caret); *fetched=1; return S_OK;
    }
    STDMETHODIMP GetStart(TfEditCookie,ITfRange**) override { return E_NOTIMPL; }
    STDMETHODIMP GetEnd(TfEditCookie,ITfRange**) override { return E_NOTIMPL; }
    STDMETHODIMP GetActiveView(ITfContextView** result) override {
        *result=view.Get(); if (!*result) return E_NOTIMPL; (*result)->AddRef(); return S_OK;
    }
    STDMETHODIMP AdviseSink(REFIID iid,IUnknown* sink,DWORD* cookie) override {
        if (iid == IID_ITfTextLayoutSink) {
            const auto hr=sink->QueryInterface(IID_PPV_ARGS(&layoutSink)); *cookie=2; return hr;
        }
        if (iid == IID_ITfTextEditSink) { *cookie=1; return S_OK; }
        return E_NOINTERFACE;
    }
    STDMETHODIMP UnadviseSink(DWORD cookie) override {
        if (cookie==2) layoutSink.Reset(); return S_OK;
    }
    STDMETHODIMP EnumViews(IEnumTfContextViews**) override { return E_NOTIMPL; }
    STDMETHODIMP GetStatus(TF_STATUS* result) override {
        auto callback=std::move(afterStatus); if (callback) callback();
        *result={}; result->dwDynamicFlags=readOnly ? TF_SD_READONLY : 0; return S_OK;
    }
    STDMETHODIMP GetAppProperty(REFGUID,ITfReadOnlyProperty**) override { return E_NOTIMPL; }
    STDMETHODIMP TrackProperties(const GUID**,ULONG,const GUID**,ULONG,ITfReadOnlyProperty**) override { return E_NOTIMPL; }
    STDMETHODIMP EnumProperties(IEnumTfProperties**) override { return E_NOTIMPL; }
    STDMETHODIMP GetDocumentMgr(ITfDocumentMgr**) override { return E_NOTIMPL; }
    STDMETHODIMP CreateRangeBackup(TfEditCookie,ITfRange*,ITfRangeBackup**) override { return E_NOTIMPL; }
    STDMETHODIMP InsertEmbeddedAtSelection(TfEditCookie,DWORD,IDataObject*,ITfRange**) override { return E_NOTIMPL; }
    STDMETHODIMP EnumCompositions(IEnumITfCompositionView**) override { return E_NOTIMPL; }
    STDMETHODIMP FindComposition(TfEditCookie,ITfRange*,IEnumITfCompositionView**) override { return E_NOTIMPL; }
    STDMETHODIMP TakeOwnership(TfEditCookie,ITfCompositionView*,ITfCompositionSink*,ITfComposition**) override { return E_NOTIMPL; }
    std::shared_ptr<Document> document;
    bool queue = false;
    bool readOnly = false;
    ComPtr<Test::Compartments> compartments;
    bool rejectSync = false;
    bool rejectRequest = false;
    bool rejectComposition = false;
    int requests = 0;
    DWORD lastFlags = 0;
    ComPtr<LayoutView> view;
    ComPtr<ITfTextLayoutSink> layoutSink;
    ComPtr<ITfEditSession> pending;
    std::deque<ComPtr<ITfEditSession>> queued;
    bool reuseSelection=false;
    ComPtr<ITfRange> liveSelection;
    std::function<void()> afterStart;
    std::function<void()> afterReadSelection;
    std::function<void()> afterStatus;
private: ULONG references = 1;
};
ITfThreadMgr* MakeFocusManager(ITfContext* context);
struct Fixture {
    ComPtr<TextService> service;
    std::shared_ptr<Document> document = std::make_shared<Document>();
    ComPtr<Context> context;
    ComPtr<Composition> composition;
    ~Fixture() {
        TextServiceTestAccess::unmodes(*service.Get());
        TextServiceTestAccess::cancel(*service.Get()); TextServiceTestAccess::untrack(*service.Get());
        context->pending.Reset(); context->queued.clear();
    }
    Fixture(const std::wstring& text, bool snapshot = true, bool next = true) {
        service.Attach(new TextService); document->text = text;
        context.Attach(new Context(document));
        serviceManager.Attach(MakeFocusManager(context.Get()));
        TextServiceTestAccess::manager(*service.Get(),serviceManager.Get());
        ComPtr<Range> range; range.Attach(new Range(document,0,static_cast<LONG>(text.size())));
        composition.Attach(new Composition(range.Get(),service.Get()));
        TextServiceTestAccess::state(*service.Get(),context.Get(),composition.Get(),snapshot,next);
    }
    ComPtr<ITfThreadMgr> serviceManager;
};
void TestCandidateLayout() {
    const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/std::to_string(GetCurrentProcessId());
    std::filesystem::create_directories(profile);
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
    EngineResult candidates;
    candidates.candidatesVisible=true;
    candidates.candidates={{L"1",L"\x66F8"},{L"2",L"\x8F38"}};
    { Fixture f(L"\x66F8",false,false);
      f.context->view.Attach(new LayoutView); f.context->queue=true;
      Success(TextServiceTestAccess::track(*f.service.Get(),f.context.Get()),"Track layout sink");
      Check(bool(f.context->layoutSink),"Layout sink subscribed");
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(TextServiceTestAccess::candidateActive(*f.service.Get()) &&
            !TextServiceTestAccess::candidateVisible(*f.service.Get()),"No layout retains pending candidates");
      f.context->view->layoutResult=S_OK;
      Success(f.context->layoutSink->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get()),"Layout ready");
      Success(f.context->layoutSink->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get()),"Duplicate layout notification");
      Check(f.context->requests==1 && f.context->lastFlags==(TF_ES_ASYNC|TF_ES_READ),"One read-only async refresh");
      Success(f.context->drain(),"Refresh without another keystroke");
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"First character candidates shown after layout");
      Check(f.document->writes.empty() && f.document->text==L"\x66F8" && f.composition->ends==0,
            "Layout refresh never edits or commits text");
      f.context->view->bounds={0,0,0,0};
      f.context->layoutSink->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->drain();
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()),"Invisible text hides candidates");
      f.context->view->bounds={100,100,100,120};
      f.context->layoutSink->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->drain();
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Zero-width caret remains a valid anchor");
      TextServiceTestAccess::untrack(*f.service.Get());
      Check(!f.context->layoutSink && !TextServiceTestAccess::candidateVisible(*f.service.Get()),"Unsubscribe hides candidates"); }
    { Fixture f(L"\x66F8",false,false);
      f.context->view.Attach(new LayoutView); f.context->queue=true;
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      Check(f.context->pending && f.context->requests==1,"Layout cancellation initial request");
      f.context->pending.Reset(); f.context->view->layoutResult=S_OK;
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      Check(f.context->pending && f.context->requests==2,"Cancelled layout session suppressed valid same-generation retry");
      f.context->drainAll(); Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Cancelled layout session could not recover"); }
    for (int cancel=0;cancel<4;++cancel) {
      Fixture f(L"\x66F8",false,false);
      f.context->view.Attach(new LayoutView); f.context->queue=true;
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      Check(bool(f.context->pending),"Layout refresh queued");
      ComPtr<ITfEditSession> stale=f.context->pending; f.context->pending.Reset();
      if (cancel==0) TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),EngineResult{});
      if (cancel==1) { f.context->rejectSync=true; f.service->OnSetFocus(FALSE); }
      if (cancel==2) f.service->OnCompositionTerminated(1,f.composition.Get());
      if (cancel==3) TextServiceTestAccess::untrack(*f.service.Get());
      f.context->view->layoutResult=S_OK;
      const auto queries=f.context->view->queries;
      Success(stale->DoEditSession(1),"Stale callback after cancellation");
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()) && f.context->view->queries==queries,
            "Cancelled candidates are never resurrected");
      // Focus loss may also have queued a mode commit. Drain any surviving session.
      f.context->drain();
    }
    { Fixture f(L"\x66F8",false,false);
      f.context->view.Attach(new LayoutView); f.context->queue=true;
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      f.context->rejectRequest=true;
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->rejectRequest=false;
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      Check(f.context->requests==2 && f.context->pending,"Failed request allows next layout retry");
      ComPtr<ITfEditSession> old=f.context->pending; f.context->pending.Reset();
      candidates.candidates={{L"1",L"\x6CD5"}};
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      f.context->view->layoutResult=S_OK;
      const auto queries=f.context->view->queries;
      old->DoEditSession(1);
      Check(f.context->view->queries==queries,"Old page callback cannot update new candidates");
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->drain();
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Latest candidates recover independently"); }
    { Fixture f(L"\x66F8",false,false);
      f.context->view.Attach(new LayoutView); f.context->queue=true;
      // Associated phrases have no live composition; preserve their caret anchor.
      Success(TextServiceTestAccess::commit(*f.service.Get(),f.context.Get(),L"\x66F8"),"Commit before associated candidates");
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      ComPtr<Context> other; other.Attach(new Context(f.document));
      f.service->OnLayoutChange(other.Get(),TF_LC_CHANGE,nullptr);
      Check(f.context->requests==0,"Other document cannot refresh pending candidates");
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->drain();
      Check(!f.context->pending && !TextServiceTestAccess::candidateVisible(*f.service.Get()),
            "Persistent no-layout waits for another notification without polling");
      f.context->view->layoutResult=S_OK;
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,f.context->view.Get());
      f.context->drain();
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Associated candidates recover after layout"); }
}

KeyEvent Character(wchar_t character) {
    KeyEvent event; event.text=std::wstring(1,character);
    event.virtualKey=character>=L'a' && character<=L'z' ? character-L'a'+'A' : character;
    return event;
}
KeyEvent Special(UINT key) { KeyEvent event; event.virtualKey=key; return event; }
void Type(Fixture& f,const wchar_t* keys) {
    for (;*keys;++keys) Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(*keys)),"Real engine did not handle sample key");
}
void Fresh(Fixture& f,const std::string& method="SmartMandarin",bool chinese=true,bool full=false) {
    TextServiceTestAccess::fresh(*f.service.Get());
    TextServiceTestAccess::start(*f.service.Get(),method,chinese,full);
    Success(TextServiceTestAccess::track(*f.service.Get(),f.context.Get()),"Track ordered context");
}
void TestCandidateEscape() {
    constexpr LPARAM press = 1;
    constexpr LPARAM repeat = (1LL << 30) | press;
    constexpr LPARAM release = static_cast<LPARAM>((1ULL << 31) | repeat);
    const auto keyDown = [](Fixture& f, LPARAM flags, bool handled) {
        BOOL eaten = FALSE;
        Success(f.service->OnTestKeyDown(f.context.Get(), VK_ESCAPE, flags, &eaten), "Query Escape press");
        Check(bool(eaten) == handled, "Incorrect Escape press query");
        if (eaten) {
            Success(f.service->OnKeyDown(f.context.Get(), VK_ESCAPE, flags, &eaten), "Dispatch Escape press");
            Check(eaten, "Queried Escape press was not consumed");
        }
    };
    const auto keyUp = [release](Fixture& f, bool handled) {
        BOOL eaten = FALSE;
        for (int query = 0; query < 2; ++query) {
            Success(f.service->OnTestKeyUp(f.context.Get(), VK_ESCAPE, release, &eaten), "Query Escape release");
            Check(bool(eaten) == handled, "Incorrect Escape release query");
        }
        Success(f.service->OnKeyUp(f.context.Get(), VK_ESCAPE, release, &eaten), "Dispatch Escape release");
        Check(bool(eaten) == handled, "Incorrect Escape release dispatch");
    };
    const auto setPreference = [](const char* method, bool enabled) {
        std::ofstream out(LoaderPreferencesPath(), std::ios::binary);
        out << "<plist><dict><key>PrimaryInputMethod</key><string>" << method
            << "</string><key>ConsumeCandidateEscapeUntilRelease</key><string>"
            << (enabled ? "true" : "false") << "</string></dict></plist>";
        Check(bool(out), "Save isolated Escape preference");
    };
    for (const auto* method : {"TraditionalMandarin", "SmartMandarin"}) {
        Check(SelectInputMethod(method), "Select phonetic engine for Escape test");
        const bool smart = std::string_view(method) == "SmartMandarin";
        const auto openCandidates = [method, smart](Fixture& f) {
            Fresh(f, method);
            Type(f, smart ? L"su3cl3" : L"su3");
            if (!TextServiceTestAccess::candidateActive(*f.service.Get()))
                Check(TextServiceTestAccess::key(*f.service.Get(), f.context.Get(), Special(VK_DOWN)), "Open phonetic candidates");
            Check(TextServiceTestAccess::candidateActive(*f.service.Get()), "No ordinary phonetic candidates");
        };
        for (bool hold : {false, true}) {
            setPreference(method, true);
            Fixture f(L"", false, false);
            openCandidates(f);
            const auto before = f.document->text;
            keyDown(f, press, true);
            Check(!TextServiceTestAccess::candidateActive(*f.service.Get()), "First Escape did not close candidates");
            const auto after = f.document->text;
            if (smart) Check(after == before, "First Escape discarded Smart composition");
            const int requests = f.context->requests;
            if (hold) {
                keyDown(f, repeat, true);
                setPreference(method, false);
                keyDown(f, repeat, true);
            }
            keyUp(f, true);
            Check(f.document->text == after && f.context->requests == requests,
                  "Escape repeats or release reentered the engine");
            keyDown(f, press, smart);
            keyUp(f, false);
        }
        {
            Fixture f(L"", false, false);
            openCandidates(f);
            keyDown(f, press, true);
            Check(!TextServiceTestAccess::candidateActive(*f.service.Get()), "Disabled experiment stopped normal Escape from closing candidates");
            keyUp(f, false);
        }
        setPreference(method, true);
        {
            Fixture f(L"", false, false);
            openCandidates(f);
            keyDown(f, press, true);
            Success(f.service->OnKillThreadFocus(), "Lose focus before Escape release");
            keyUp(f, false);
        }
        {
            Fixture f(L"", false, false);
            openCandidates(f);
            f.context->rejectRequest = true;
            BOOL eaten = TRUE;
            Success(f.service->OnKeyDown(f.context.Get(), VK_ESCAPE, press, &eaten), "Reject Escape edit session");
            Check(!eaten, "Rejected Escape edit must leave key to the host");
            keyUp(f, false);
        }
        for (bool enabled : {true, false}) {
            setPreference(method, enabled);
            Fixture f(L"", false, false);
            Fresh(f, method);
            Type(f, L"su3");
            const auto commit = smart ? Special(VK_RETURN) : Character(L'1');
            Check(TextServiceTestAccess::key(*f.service.Get(), f.context.Get(), commit),
                  "Commit a character with associated phrases");
            Check(TextServiceTestAccess::candidateActive(*f.service.Get()) &&
                  !TextServiceTestAccess::composition(*f.service.Get()) && f.document->text == L"你",
                  "Expected post-commit associated phrases with no composition");
            keyDown(f, press, true);
            Check(!TextServiceTestAccess::candidateActive(*f.service.Get()) && f.document->text == L"你",
                  "Escape changed committed text or left associated phrases open");
            const int requests = f.context->requests;
            keyDown(f, repeat, enabled);
            keyDown(f, repeat, enabled);
            keyUp(f, enabled);
            keyDown(f, press, false);
            keyUp(f, false);
            Check(f.context->requests == requests && f.document->text == L"你",
                  "Later Escape events reentered the engine or changed committed text");
        }
    }
    setPreference("SmartMandarin", false);
    Check(SelectInputMethod("SmartMandarin"), "Restore isolated phonetic test profile");
}
void TestShiftToggle() {
    struct KeyboardState {
        BYTE saved[256]{};
        KeyboardState() { Check(GetKeyboardState(saved) != 0, "Read thread keyboard state"); BYTE clear[256]{}; SetKeyboardState(clear); }
        ~KeyboardState() { SetKeyboardState(saved); }
    } keyboard;
    const auto preference = [](bool enabled, const char* timeout) {
        std::ofstream out(LoaderPreferencesPath(), std::ios::binary);
        out << "<plist><dict><key>ToggleInputModeWithShift</key><string>" << (enabled ? "true" : "false")
            << "</string><key>ShiftToggleTimeoutMilliseconds</key><string>" << timeout << "</string></dict></plist>";
    };
    const auto press = [](Fixture& f, UINT side, LPARAM flags = 0) {
        BOOL eaten = FALSE;
        Success(f.service->OnTestKeyDown(f.context.Get(), side, flags, &eaten), "Test Shift press");
        Check(eaten, "Enabled Shift was not offered to OnKeyDown");
        Success(f.service->OnKeyDown(f.context.Get(), side, flags, &eaten), "Shift press");
        Check(!eaten, "Shift down must remain available to the host");
    };
    for (const auto& value : {std::pair<const char*, DWORD>{"300",300}, {"500",500}, {"1000",1000}, {"5000",5000}, {"unlimited",0}})
        for (UINT side : {VK_LSHIFT, VK_RSHIFT}) {
            preference(true, value.first);
            Fixture f(L"", false, false); Fresh(f);
            press(f, side);
            const auto start = TextServiceTestAccess::shiftStart(*f.service.Get());
            const auto duration = value.second ? value.second : 60000;
            Check(TextServiceTestAccess::shiftReady(*f.service.Get(), f.context.Get(), side, start + duration), "Shift upper bound rejected");
            Check(TextServiceTestAccess::shiftReady(*f.service.Get(), f.context.Get(), side, start + duration + 1) == !value.second,
                "Shift upper bound or unlimited behavior incorrect");
            Check(!TextServiceTestAccess::shiftReady(*f.service.Get(), f.context.Get(), side == VK_LSHIFT ? VK_RSHIFT : VK_LSHIFT, start),
                "Opposite Shift release accepted");
            press(f, side, static_cast<LPARAM>(1ULL << 30));
            Check(TextServiceTestAccess::shiftStart(*f.service.Get()) == start, "Repeated Shift restarted the clock");
            if (value.second) {
                TextServiceTestAccess::shiftStart(*f.service.Get(), GetTickCount64() - value.second - 10);
                BOOL eaten = TRUE;
                f.service->OnTestKeyUp(f.context.Get(), side, 0, &eaten);
                Check(!eaten && TextServiceTestAccess::chinese(*f.service.Get()), "Expired Shift changed mode");
            }
        }
    for (const auto& method : kInputMethods) {
        preference(true, "unlimited");
        Fixture f(L"", false, false); Fresh(f, method.identifier);
        for (bool target : {false, true}) {
            press(f, VK_SHIFT); // Generic VK_SHIFT must normalize using its scan code.
            BOOL eaten = FALSE;
            f.service->OnTestKeyUp(f.context.Get(), VK_SHIFT, 0, &eaten); Check(eaten, "Shift release not offered");
            f.service->OnTestKeyUp(f.context.Get(), VK_SHIFT, 0, &eaten); Check(eaten, "Repeated test callback consumed gesture");
            f.service->OnKeyUp(f.context.Get(), VK_SHIFT, 0, &eaten);
            Check(eaten && TextServiceTestAccess::chinese(*f.service.Get()) == target, "Four-method Shift mode transition failed");
            f.service->OnKeyUp(f.context.Get(), VK_SHIFT, 0, &eaten); Check(!eaten, "Duplicate release toggled twice");
        }
        press(f, VK_RSHIFT);
        BOOL eaten = FALSE;
        f.service->OnTestKeyDown(f.context.Get(), VK_LEFT, 0, &eaten);
        press(f, VK_RSHIFT, static_cast<LPARAM>(1ULL << 30));
        f.service->OnKeyUp(f.context.Get(), VK_RSHIFT, 0, &eaten);
        Check(!eaten && TextServiceTestAccess::chinese(*f.service.Get()), "Chord/repeat re-armed Shift");
        press(f, VK_LSHIFT); press(f, VK_RSHIFT);
        f.service->OnKeyUp(f.context.Get(), VK_RSHIFT, 0, &eaten);
        Check(!eaten, "Mixed Shift keys toggled");
        press(f, VK_LSHIFT); f.service->OnKillThreadFocus();
        f.service->OnKeyUp(f.context.Get(), VK_LSHIFT, 0, &eaten); Check(!eaten, "Focus loss retained Shift gesture");
    }
    preference(true, "300");
    { Fixture f(L"", false, false); Fresh(f); press(f, VK_SHIFT, static_cast<LPARAM>(0x36ULL << 16));
      const auto start = TextServiceTestAccess::shiftStart(*f.service.Get());
      preference(true, "5000");
      Check(!TextServiceTestAccess::shiftReady(*f.service.Get(), f.context.Get(), VK_RSHIFT, start + 400),
            "A setting change extended an active Shift gesture");
      TextServiceTestAccess::shiftStart(*f.service.Get(), GetTickCount64() - 400);
      BOOL eaten = TRUE;
      f.service->OnTestKeyUp(f.context.Get(), VK_SHIFT, static_cast<LPARAM>(0x36ULL << 16), &eaten);
      Check(!eaten, "Generic right Shift ignored its captured timeout");
      press(f, VK_RSHIFT);
      Check(TextServiceTestAccess::shiftReady(*f.service.Get(), f.context.Get(), VK_RSHIFT,
                TextServiceTestAccess::shiftStart(*f.service.Get()) + 400), "New Shift gesture did not adopt its new timeout");
      ComPtr<Context> other; other.Attach(new Context(f.document));
      Check(!TextServiceTestAccess::shiftReady(*f.service.Get(), other.Get(), VK_RSHIFT,
                TextServiceTestAccess::shiftStart(*f.service.Get())), "Shift gesture crossed contexts"); }
    preference(false, "unlimited");
    { Fixture f(L"",false,false); Fresh(f); BOOL eaten = TRUE;
      f.service->OnTestKeyDown(f.context.Get(), VK_SHIFT, 0, &eaten); Check(!eaten, "Disabled Shift ate test key");
      f.service->OnKeyDown(f.context.Get(), VK_SHIFT, 0, &eaten);
      f.service->OnKeyUp(f.context.Get(), VK_SHIFT, 0, &eaten);
      Check(!eaten && TextServiceTestAccess::chinese(*f.service.Get()), "Disabled Shift switched mode"); }
    std::cout << "Shift limits, disabled mode, two sides, repeats, chords, focus and four methods passed\n";
}

void TestCapsLock() {
    const auto savePreference=[](bool enabled, bool shiftFollowsCaps = false) {
        std::ofstream output(LoaderPreferencesPath(),std::ios::binary);
        output << "<plist><dict><key>IgnoreCapsLockInChinese</key><string>"
               << (enabled ? "true" : "false") << "</string><key>ShiftFollowsCapsLock</key><string>"
               << (shiftFollowsCaps ? "true" : "false") << "</string>"
               << "<key>PrimaryInputMethod</key><string>SmartMandarin</string></dict></plist>";
    };
    auto caps=Character(L'S'); caps.capsLock=true;
    for (const auto& method : kInputMethods) {
        const std::wstring reading=IsTableInputMethod(method.identifier) ? L"尸" : L"ㄋ";
        { Fixture f(L"",false,false); Fresh(f,method.identifier);
          Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),caps),"Default Caps Lock key rejected");
          Check(f.document->text==reading,"Default Chinese Caps Lock did not compose");
          auto back=Special(VK_BACK); back.capsLock=true;
          Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),back),"Caps Lock Backspace rejected");
          Check(f.document->text.empty(),"Caps Lock Backspace did not edit Chinese reading"); }
    }
    for (bool enabled : {false,true}) {
        savePreference(enabled);
        for (const auto& method : kInputMethods) {
            const std::wstring reading=IsTableInputMethod(method.identifier) ? L"尸" : L"ㄋ";
            { Fixture f(L"",false,false); Fresh(f,method.identifier);
              Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),caps),"Configured Caps Lock key rejected");
              Check(f.document->text==(enabled ? reading : L"s"),"Caps Lock preference did not change Chinese input"); }
            // Keep the existing Shift literal behavior, including its case.
            { Fixture f(L"",false,false); Fresh(f,method.identifier);
              auto shift=Character(L'S'); shift.shift=true;
              Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),shift),"Shift literal rejected");
              Check(f.document->text==L"s","Caps Lock preference changed existing Shift literal behavior"); }
            for (bool locked : {false,true}) for (bool shifted : {false,true}) {
                auto english=Character(locked!=shifted ? L'S' : L's');
                english.capsLock=locked; english.shift=shifted;
                { Fixture f(L"",false,false); Fresh(f,method.identifier,false,false);
                  Check(!TextServiceTestAccess::wants(*f.service.Get(),english),"Halfwidth English must remain with host"); }
                { Fixture f(L"",false,false); Fresh(f,method.identifier,false,true);
                  Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),english),"Fullwidth English rejected");
                  Check(f.document->text==(locked!=shifted ? L"Ｓ" : L"ｓ"),"English Caps Lock/Shift case changed"); }
            }
        }
    }
    { Fixture f(L"",false,false); Fresh(f);
      for (wchar_t c : std::wstring(L"su3cl3")) {
          auto event=Character(c>=L'a' && c<=L'z' ? c-L'a'+L'A' : c); event.capsLock=true;
          Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event),"Caps Lock sentence key rejected");
      }
      Check(f.document->text==L"你好","Caps Lock sentence lost Chinese readings");
      auto enter=Special(VK_RETURN); enter.capsLock=true;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),enter),"Caps Lock commit rejected");
      Check(f.document->text==L"你好" && !TextServiceTestAccess::engineComposition(*f.service.Get()),"Caps Lock sentence commit failed"); }
    for (bool ignore : {false, true}) for (bool follow : {false, true}) {
        savePreference(ignore, follow);
        for (const auto& method : kInputMethods) for (bool locked : {false, true}) {
            for (wchar_t letter : std::wstring(L"ASZ")) {
                Fixture f(L"",false,false); Fresh(f,method.identifier);
                auto event=Character(letter); event.shift=true; event.capsLock=locked;
                Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event), "Shift/Caps letter rejected");
                const wchar_t expected=ignore && follow && locked ? letter : letter-L'A'+L'a';
                Check(f.document->text==std::wstring(1,expected), "Shift literal did not follow Caps lamp or preserve opt-out");
            }
            { Fixture f(L"",false,false); Fresh(f,method.identifier);
              auto event=Character(L'S'); event.capsLock=locked;
              Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event), "Unshifted case key rejected");
              const std::wstring reading=IsTableInputMethod(method.identifier) ? L"尸" : L"ㄋ";
              Check(f.document->text==(!ignore && locked ? L"s" : reading), "Shift option changed unshifted Chinese input"); }
            for (bool shifted : {false, true}) {
                auto event=Character(locked!=shifted ? L'S' : L's'); event.shift=shifted; event.capsLock=locked;
                { Fixture f(L"",false,false); Fresh(f,method.identifier,false,false);
                  Check(!TextServiceTestAccess::wants(*f.service.Get(),event), "New Shift option intercepted halfwidth English"); }
                { Fixture f(L"",false,false); Fresh(f,method.identifier,false,true);
                  Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event), "New Shift option rejected English");
                  Check(f.document->text==(locked!=shifted ? L"Ｓ" : L"ｓ"), "New Shift option changed English Caps/Shift case"); }
            }
        }
    }
    // The opt-in takes priority over the old Smart-only uppercase preference,
    // including changes applied to an already open, idle TSF session.
    { std::ofstream out(SmartMandarinPreferencesPath()); out << "<plist><dict>"
        "<key>ShiftKeyAlwaysCommitUppercaseCharacters</key><string>true</string></dict></plist>"; }
    savePreference(true, false);
    Check(SelectInputMethod("SmartMandarin"),"Select Smart for live Shift case policy");
    { Fixture f(L"",false,false); Fresh(f);
      auto event=Character(L'S'); event.shift=true;
      ComPtr<ITfCompartmentMgr> modeManager; Success(f.serviceManager.As(&modeManager),"Query case test host modes");
      ComPtr<ITfCompartment> open, conversion;
      Success(modeManager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE,&open),"Case test open compartment");
      Success(modeManager->GetCompartment(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION,&conversion),"Case test conversion compartment");
      VARIANT mode{}; mode.vt=VT_I4; mode.lVal=1; Success(open->SetValue(1,&mode),"Initialize case test open mode");
      mode.lVal=TF_CONVERSIONMODE_NATIVE; Success(conversion->SetValue(1,&mode),"Initialize case test conversion mode");
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event) && f.document->text==L"S", "Old uppercase setting lost");
      savePreference(true, true);
      const auto* oldCaseEngine=TextServiceTestAccess::engine(*f.service.Get());
      // requestKey bypasses OnTestKeyDown; exercise the same settings boundary
      // that the native TSF key callback invokes before it queues a key.
      f.service->syncInputMethod(); f.context->drainAll();
      Check(LoadFrontendSettings().shiftFollowsCapsLock,"Live Shift setting was lost during synchronization");
      const auto boundaryDetail="Live Shift settings boundary did not replace controlled session: observed="+ObservedInputMethod()+
          " queued="+std::to_string(TextServiceTestAccess::queued(*f.service.Get()));
      Check(oldCaseEngine!=TextServiceTestAccess::engine(*f.service.Get()),boundaryDetail.c_str());
      const bool accepted=TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event);
      const auto detail="New case option did not override old uppercase setting live: " +
          OpenVanilla::OVUTF8::FromUTF16(f.document->text) + " method=" + f.service->effectiveInputMethod();
      Check(accepted && f.document->text==L"Ss", detail.c_str());
      event.capsLock=true;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event) && f.document->text==L"SsS", "Caps lamp on did not uppercase live");
      savePreference(true, false); event.capsLock=false;
      f.service->syncInputMethod(); f.context->drainAll();
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),event) && f.document->text==L"SsSS", "Disabling case option did not restore old uppercase setting"); }
    std::cout << "Caps Lock defaults, four-method Shift lamp matrix, live precedence and English case passed\n";
}
class SelectionEdit final : public ITfEditRecord {
public:
    STDMETHODIMP QueryInterface(REFIID iid,void** result) override {
        if (!result) return E_POINTER; *result=nullptr;
        if (iid!=IID_IUnknown && iid!=IID_ITfEditRecord) return E_NOINTERFACE;
        *result=static_cast<ITfEditRecord*>(this); AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override { return --references_; }
    STDMETHODIMP GetSelectionStatus(BOOL* changed) override { *changed=TRUE; return S_OK; }
    STDMETHODIMP GetTextAndPropertyUpdates(DWORD,const GUID**,ULONG,IEnumTfRanges**) override { return E_NOTIMPL; }
private: ULONG references_=1;
};
class FocusManager final : public ITfThreadMgr,public ITfDocumentMgr,public ITfKeystrokeMgr {
public:
    explicit FocusManager(ITfContext* context) : context_(context) {
        compartments.Attach(new Test::Compartments); global.Attach(new Test::Compartments);
    }
    STDMETHODIMP QueryInterface(REFIID iid,void** result) override {
        if (!result) return E_POINTER; *result=nullptr;
        if (iid==IID_ITfCompartmentMgr) return compartments->QueryInterface(iid,result);
        if (iid==IID_IUnknown || iid==IID_ITfThreadMgr) *result=static_cast<ITfThreadMgr*>(this);
        else if (iid==IID_ITfDocumentMgr) *result=static_cast<ITfDocumentMgr*>(this);
        else if (iid==IID_ITfKeystrokeMgr) *result=static_cast<ITfKeystrokeMgr*>(this);
        else return E_NOINTERFACE;
        AddRef(); return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return ++references_; }
    STDMETHODIMP_(ULONG) Release() override { auto left=--references_; if (!left) delete this; return left; }
    STDMETHODIMP Activate(TfClientId* client) override { *client=1; return S_OK; }
    STDMETHODIMP Deactivate() override { return S_OK; }
    STDMETHODIMP CreateDocumentMgr(ITfDocumentMgr**) override { return E_NOTIMPL; }
    STDMETHODIMP EnumDocumentMgrs(IEnumTfDocumentMgrs**) override { return E_NOTIMPL; }
    STDMETHODIMP GetFocus(ITfDocumentMgr** document) override { *document=static_cast<ITfDocumentMgr*>(this); AddRef(); return S_OK; }
    STDMETHODIMP SetFocus(ITfDocumentMgr*) override { return E_NOTIMPL; }
    STDMETHODIMP AssociateFocus(HWND,ITfDocumentMgr*,ITfDocumentMgr**) override { return E_NOTIMPL; }
    STDMETHODIMP IsThreadFocus(BOOL* focus) override { *focus=threadFocused; return S_OK; }
    STDMETHODIMP GetFunctionProvider(REFCLSID,ITfFunctionProvider**) override { return E_NOTIMPL; }
    STDMETHODIMP EnumFunctionProviders(IEnumTfFunctionProviders**) override { return E_NOTIMPL; }
    STDMETHODIMP GetGlobalCompartment(ITfCompartmentMgr** manager) override {
        *manager=global.Get(); (*manager)->AddRef(); return S_OK;
    }
    STDMETHODIMP CreateContext(TfClientId,DWORD,IUnknown*,ITfContext**,TfEditCookie*) override { return E_NOTIMPL; }
    STDMETHODIMP Push(ITfContext*) override { return E_NOTIMPL; }
    STDMETHODIMP Pop(DWORD) override { return E_NOTIMPL; }
    STDMETHODIMP GetTop(ITfContext** context) override { *context=context_.Get(); if (*context) (*context)->AddRef(); return S_OK; }
    STDMETHODIMP GetBase(ITfContext** context) override { return GetTop(context); }
    STDMETHODIMP EnumContexts(IEnumTfContexts**) override { return E_NOTIMPL; }
    STDMETHODIMP AdviseKeyEventSink(TfClientId,ITfKeyEventSink*,BOOL) override { return S_OK; }
    STDMETHODIMP UnadviseKeyEventSink(TfClientId) override { return S_OK; }
    STDMETHODIMP GetForeground(CLSID*) override { return E_NOTIMPL; }
    STDMETHODIMP TestKeyDown(WPARAM,LPARAM,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP TestKeyUp(WPARAM,LPARAM,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP KeyDown(WPARAM,LPARAM,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP KeyUp(WPARAM,LPARAM,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP GetPreservedKey(ITfContext*,const TF_PRESERVEDKEY*,GUID*) override { return E_NOTIMPL; }
    STDMETHODIMP IsPreservedKey(REFGUID,const TF_PRESERVEDKEY*,BOOL*) override { return E_NOTIMPL; }
    STDMETHODIMP PreserveKey(TfClientId client,REFGUID guid,const TF_PRESERVEDKEY* key,const WCHAR*,ULONG) override {
        Check(client==1 && guid==kSymbolShortcutGuid && key->uVKey==VK_OEM_COMMA &&
              key->uModifiers==(TF_MOD_CONTROL|TF_MOD_ALT),"Wrong preserved symbol chord");
        ++preserves; return preserveResult;
    }
    STDMETHODIMP UnpreserveKey(REFGUID guid,const TF_PRESERVEDKEY* key) override {
        Check(guid==kSymbolShortcutGuid && key->uVKey==VK_OEM_COMMA &&
              key->uModifiers==(TF_MOD_CONTROL|TF_MOD_ALT),"Wrong unpreserved symbol chord");
        ++unpreserves; return S_OK;
    }
    STDMETHODIMP SetPreservedKeyDescription(REFGUID,const WCHAR*,ULONG) override { return E_NOTIMPL; }
    STDMETHODIMP GetPreservedKeyDescription(REFGUID,BSTR*) override { return E_NOTIMPL; }
    STDMETHODIMP SimulatePreservedKey(ITfContext*,REFGUID,BOOL*) override { return E_NOTIMPL; }
    int preserves=0,unpreserves=0;
    HRESULT preserveResult=S_OK;
    bool threadFocused=true;
    void context(ITfContext* value) { context_=value; }
    ComPtr<Test::Compartments> compartments;
    ComPtr<Test::Compartments> global;
private: ULONG references_=1; ComPtr<ITfContext> context_;
};
ITfThreadMgr* MakeFocusManager(ITfContext* context) { return new FocusManager(context); }
void TestSymbolShortcut() {
    const auto saveShortcutPreference=[](bool enabled) {
        std::ifstream input(LoaderPreferencesPath(),std::ios::binary);
        const std::string xml{std::istreambuf_iterator<char>(input),std::istreambuf_iterator<char>()};
        std::unique_ptr<OpenVanilla::PVPlistValue> values(xml.empty()
            ? new OpenVanilla::PVPlistValue(OpenVanilla::PVPlistValue::Dictionary)
            : OpenVanilla::PVPropertyList::ParsePlistFromString(xml.c_str()));
        Check(bool(values),"Read symbol shortcut preferences");
        values->setKeyValue("SymbolPanelShortcutEnabled",enabled ? "true" : "false");
        std::ofstream output(LoaderPreferencesPath(),std::ios::binary);
        output << "<plist>" << *values << "</plist>";
    };
    BYTE previous[256]{}; Check(GetKeyboardState(previous)!=0,"Read keyboard state");
    struct RestoreKeyboard { BYTE* state; ~RestoreKeyboard() { SetKeyboardState(state); } } restore{previous};
    BYTE keys[256]{}; SetKeyboardState(keys);
    { Fixture f(L"");
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      TextServiceTestAccess::preserveSymbols(*f.service.Get());
      TextServiceTestAccess::preserveSymbols(*f.service.Get());
      Check(manager->preserves==1,"Symbol chord registered twice");
      Success(f.service->Deactivate(),"Deactivate preserved symbol chord");
      Check(manager->unpreserves==1,"Deactivate left symbol chord registered");
      TextServiceTestAccess::unpreserveSymbols(*f.service.Get());
      Check(manager->unpreserves==1,"Symbol chord unregistered twice"); }
    { Fixture f(L"");
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      manager->preserveResult=TF_E_ALREADY_EXISTS;
      TextServiceTestAccess::preserveSymbols(*f.service.Get());
      TextServiceTestAccess::unpreserveSymbols(*f.service.Get());
      Check(manager->unpreserves==0,"Failed registration removed another command"); }
    for (const auto& method : {"SmartMandarin","TraditionalMandarin","Generic-cj-cin","Generic-simplex-cin"})
      for (bool chinese : {false,true}) {
        Check(SelectInputMethod(method),"Select symbol shortcut method");
        Fixture f(L"\x3105",false,false);
        f.context->view.Attach(new LayoutView);
        TextServiceTestAccess::start(*f.service.Get(),method,chinese);
        BOOL eaten=FALSE;
        Success(f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten),"Open preserved symbols");
        if (!chinese) {
          Check(!eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()) && f.document->writes.empty(),
                "English mode intercepted symbol shortcut");
          continue;
        }
        Check(eaten && TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Symbol chord unavailable in input mode");
        const auto generation=TextServiceTestAccess::symbolGeneration(*f.service.Get());
        Success(f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten),"Repeat preserved symbols");
        Check(eaten && TextServiceTestAccess::symbolGeneration(*f.service.Get())==generation,
              "Repeated shortcut rebuilt the panel");
        Check(f.document->text==L"\x3105" && f.composition->ends==0 && f.document->writes.empty(),
              "Opening symbols changed unfinished composition");
        Success(f.service->OnKeyDown(f.context.Get(),VK_ESCAPE,0,&eaten),"Escape symbols");
        MSG message{}; while (PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) DispatchMessageW(&message);
        Check(eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()) && f.composition->ends==0,
              "Escape did not dismiss only symbols");
        Success(f.service->OnPreservedKey(f.context.Get(),GUID_NULL,&eaten),"Unknown preserved command");
        Check(!eaten,"Unknown preserved command swallowed");
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get()); manager->threadFocused=false;
        f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
        Check(!eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Unfocused symbols opened");
        manager->threadFocused=true;
        for (UINT blocked : {VK_RMENU,VK_SHIFT,VK_LWIN,VK_RWIN}) {
          keys[blocked]=0x80; SetKeyboardState(keys);
          f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
          Check(!eaten,"AltGr/extra modifier opened symbols");
          keys[blocked]=0; SetKeyboardState(keys);
        }
        f.context->compartments->get(GUID_COMPARTMENT_KEYBOARD_DISABLED)->value=1;
        f.context->compartments->get(GUID_COMPARTMENT_KEYBOARD_DISABLED)->type=VT_I4;
        f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
        Check(!eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Disabled symbols opened");
      }
    Check(SelectInputMethod("SmartMandarin"),"Restore shortcut input method");
    { Fixture f(L"\x3105",false,false); f.context->view.Attach(new LayoutView);
      TextServiceTestAccess::start(*f.service.Get(),"SmartMandarin");
      keys[VK_CONTROL]=keys[VK_LCONTROL]=keys[VK_MENU]=keys[VK_LMENU]=0x80; SetKeyboardState(keys);
      BOOL eaten=FALSE;
      Success(f.service->OnTestKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten),"Test normal symbol chord");
      Check(eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()),"TestKeyDown changed UI");
      Success(f.service->OnKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten),"Normal symbol chord");
      Check(eaten && TextServiceTestAccess::symbolsVisible(*f.service.Get()) && f.document->writes.empty(),
            "Normal key path fell through to punctuation engine");
      f.service->OnKillThreadFocus();
      Check(TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Thread focus loss dismissed the symbol palette"); }
    { Fixture f(L"",false,false); Fresh(f);
      f.context->view.Attach(new LayoutView);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      TextServiceTestAccess::preserveSymbols(*f.service.Get());
      Check(manager->preserves==1,"Enabled Chinese chord not registered");
      f.service->toggleChineseMode();
      Check(!f.service->isChineseMode() && manager->unpreserves==1,"English retained preserved chord");
      BOOL eaten=TRUE;
      f.service->OnTestKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten);
      Check(!eaten,"English TestKeyDown intercepted chord");
      f.service->OnKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten);
      Check(!eaten && f.document->text.empty(),"English KeyDown intercepted chord");
      f.service->toggleChineseMode();
      Check(f.service->isChineseMode() && manager->preserves==2,"Chinese did not restore preserved chord");
      saveShortcutPreference(false);
      f.service->OnSetThreadFocus();
      Check(manager->unpreserves==2,"Disabled setting retained preserved chord after focus");
      f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
      Check(!eaten && !TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Disabled preserved chord opened symbols");
      f.service->OnTestKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten);
      Check(!eaten,"Disabled setting TestKeyDown intercepted chord");
      f.service->OnKeyDown(f.context.Get(),VK_OEM_COMMA,0,&eaten);
      Check(!eaten && f.document->text.empty(),"Disabled setting fell through to punctuation");
      Success(f.service->showSymbols(),"Disabled shortcut retains menu symbols");
      Check(TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Disabled shortcut hid menu entry");
      TextServiceTestAccess::closeSymbols(*f.service.Get());
      saveShortcutPreference(true);
      f.service->OnSetThreadFocus();
      Check(manager->preserves==3,"Re-enabled setting did not register on focus");
      f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
      Check(eaten && TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Re-enabled shortcut did not open symbols");
      f.service->OnSetFocus(FALSE);
      Check(manager->unpreserves==3,"Inactive input method retained preserved chord");
      f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten);
      Check(!eaten && TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Inactive input method dismissed the palette or intercepted its shortcut");
      f.service->OnSetFocus(TRUE);
      Check(manager->preserves==4,"Active input method did not restore preserved chord");
    }
}
void TestSymbolReopen() {
    BYTE previous[256]{}; Check(GetKeyboardState(previous)!=0,"Read reopen keyboard state");
    struct RestoreKeyboard { BYTE* state; ~RestoreKeyboard() { SetKeyboardState(state); } } restore{previous};
    BYTE keys[256]{}; Check(SetKeyboardState(keys)!=0,"Clear reopen modifiers");
    const HWND previousFocus=GetFocus(); SetFocus(nullptr);
    struct RestoreFocus { HWND window; ~RestoreFocus() { if (IsWindow(window)) SetFocus(window); } } focus{previousFocus};
    for (int ownerMode=0; ownerMode<4; ++ownerMode) {
        Fixture f(L"",false,false); Fresh(f);
        f.context->view.Attach(new LayoutView);
        // Establish the same successful first opening as the reported flow.
        Success(f.service->showSymbols(),"Initial symbol opening");
        Check(TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Initial palette not visible");
        if (ownerMode==1) f.context->view->returnNullOwner=true;
        if (ownerMode==2) f.context->view->ownerResult=E_FAIL;
        if (ownerMode==3) f.context->view.Reset();
        for (int cycle=0; cycle<3; ++cycle) {
            BOOL eaten=FALSE;
            Success(f.service->OnTestKeyDown(f.context.Get(),VK_ESCAPE,0,&eaten),"Test palette Escape");
            Check(eaten,"Palette Escape was not reserved");
            Success(f.service->OnKeyDown(f.context.Get(),VK_ESCAPE,0,&eaten),"Close palette with Escape");
            MSG message{}; while (PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) DispatchMessageW(&message);
            Check(eaten && !SymbolPanel::visibleWindow(),"Escape retained a visible palette");
            if (cycle%2==0) Success(f.service->showSymbols(),"Menu reopen without editor HWND");
            else {
                Success(f.service->OnPreservedKey(f.context.Get(),kSymbolShortcutGuid,&eaten),"Shortcut reopen without editor HWND");
                Check(eaten,"Shortcut refused focused windowless context");
            }
            Check(TextServiceTestAccess::symbolsVisible(*f.service.Get()),"Reopened palette not visible");
            Check(GetWindow(SymbolPanel::visibleWindow(),GW_OWNER)==TextServiceTestAccess::symbolDispatch(*f.service.Get()),
                "Reopened palette lost its independent owner");
        }
        TextServiceTestAccess::closeSymbols(*f.service.Get());
        f.context->readOnly=true;
        Check(FAILED(f.service->showSymbols()),"Read-only windowless context opened palette");
        f.context->readOnly=false;
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get()); manager->threadFocused=false;
        Check(FAILED(f.service->showSymbols()),"Unfocused windowless context opened palette");
    }
    { Fixture stale(L"",false,false); Fresh(stale);
      Success(stale.service->showSymbols(),"Show palette before DWM cloak");
      const HWND old=SymbolPanel::visibleWindow();
      BOOL cloak=TRUE;
      Success(DwmSetWindowAttribute(old,DWMWA_CLOAK,&cloak,sizeof(cloak)),"Cloak stale palette");
      DwmFlush();
      Check(IsWindowVisible(old),"Cloak fixture must retain WS_VISIBLE");
      Fixture active(L"",false,false); Fresh(active);
      Success(active.service->showSymbols(),"Open past cloaked palette");
      Check(TextServiceTestAccess::symbolsVisible(*active.service.Get()),"Cloaked palette blocked a new opening"); }
    { Fixture f(L"",false,false); Fresh(f); f.context->view.Attach(new LayoutView);
      Success(f.service->OnSetThreadFocus(),"Create independent dispatch owner");
      BOOL cloak=TRUE;
      const HWND dispatch=TextServiceTestAccess::symbolDispatch(*f.service.Get());
      Success(DwmSetWindowAttribute(dispatch,DWMWA_CLOAK,&cloak,sizeof(cloak)),"Cloak independent owner");
      DwmFlush();
      Success(f.service->showSymbols(),"Use document owner in a cloaked host");
      Check(TextServiceTestAccess::symbolsVisible(*f.service.Get()) &&
          GetWindow(SymbolPanel::visibleWindow(),GW_OWNER)==f.context->view->owner,
          "Cloaked independent owner hid its palette");
      const HWND palette=SymbolPanel::visibleWindow();
      SetWindowPos(palette,nullptr,-30000,-30000,0,0,SWP_NOZORDER|SWP_NOSIZE|SWP_NOACTIVATE);
      Success(f.service->showSymbols(),"Restore misplaced existing palette");
      RECT bounds{}; GetWindowRect(palette,&bounds); MONITORINFO monitor{sizeof(monitor)};
      GetMonitorInfoW(MonitorFromWindow(palette,MONITOR_DEFAULTTONEAREST),&monitor);
      Check(bounds.left>=monitor.rcWork.left && bounds.top>=monitor.rcWork.top,
          "Existing palette remained outside the work area"); }
    std::cout << "Symbol Escape reopen, windowless contexts and cloaked palette replacement passed\n";
}
void TestHostContracts() {
    const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/std::to_string(GetCurrentProcessId());
    std::filesystem::create_directories(profile);
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
    { Fixture f(L"\x3105",false,false);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
      conversion->type=open->type=VT_I4; conversion->value=TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE; open->value=1;
      Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe host mode changes");
      VARIANT value{}; value.vt=VT_I4; value.lVal=0;
      Success(conversion->SetValue(1,&value),"Host conversion change");
      Check(conversion->writes==1 && conversion->reentrantWrites==0 && open->writes==0,
            "Mode notification wrote back into TSF");
      Check(f.context->requests==1 && f.context->lastFlags==(TF_ES_ASYNC|TF_ES_READWRITE) && f.context->pending,
            "Host mode requested synchronous edit");
      Check(f.composition->ends==0 && f.service->isChineseMode() && f.service->isFullWidthMode(),
            "Host mode committed or switched during notification");
      f.context->drainAll();
      Check(!f.service->isChineseMode() && !f.service->isFullWidthMode() && f.composition->ends==1 &&
            f.document->text==L"\x3105" && conversion->writes==1 && open->writes==1 && open->value==0,
            "Host mode did not adopt both flags without echo and reconcile outside notification");
      open->writeResult=E_ACCESSDENIED; f.service->toggleChineseMode();
      Check(!f.service->isChineseMode() && conversion->writes==1,"Rejected mode write changed local state");
      open->writeResult=S_OK; conversion->writeResult=E_ACCESSDENIED;
      f.service->toggleChineseMode();
      Check(!f.service->isChineseMode() && open->value==0 && conversion->value==0,
            "Second compartment failure left a partially changed mode");
      f.service->toggleFullWidthMode();
      Check(!f.service->isFullWidthMode(),"Rejected width write changed local state"); }
    { Fixture f(L"text",false,false);
      f.context->view.Attach(new LayoutView);
      f.context->view->layoutResult=S_OK;
      EngineResult candidates; candidates.candidatesVisible=true; candidates.candidates={{L"1",L"candidate"}};
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()) &&
            TextServiceTestAccess::candidateOwner(*f.service.Get())==f.context->view->owner,"Candidate lacks native owner");
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,nullptr);
      auto stale=f.context->pending; f.context->pending.Reset();
      Check(bool(stale),"Deferred candidate callback missing");
      f.service->OnKillThreadFocus(); stale->DoEditSession(1);
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()) && f.composition->ends==0 &&
            TextServiceTestAccess::candidateActive(*f.service.Get()),"UI focus loss replayed UI or destroyed composition");
      f.service->OnSetThreadFocus(); f.context->drainAll();
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Refocus did not restore valid candidates");
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get()); manager->threadFocused=false;
      f.service->OnLayoutChange(f.context.Get(),TF_LC_CHANGE,nullptr);
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()) && !f.context->pending,"Unfocused UI thread displayed candidates");
      manager->threadFocused=true;
      f.context->view->returnNullOwner=true;
      HWND previous=GetFocus(); SetFocus(nullptr);
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()),"NULL owner produced unowned popup");
      SetFocus(f.context->view->owner);
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()) &&
            TextServiceTestAccess::candidateOwner(*f.service.Get())==f.context->view->owner,"NULL GetWnd did not use GetFocus fallback");
      f.context->view->ownerResult=E_FAIL;
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(TextServiceTestAccess::candidateVisible(*f.service.Get()),"Failed GetWnd did not use valid focus fallback");
      SetFocus(previous);
      manager->context(nullptr);
      TextServiceTestAccess::candidates(*f.service.Get(),f.context.Get(),candidates);
      Check(!TextServiceTestAccess::candidateVisible(*f.service.Get()),"Non-top context displayed candidates"); }
    { Fixture f(L"\x3105",false,false);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      conversion->type=VT_I4; conversion->value=TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE;
      Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe denied host mode");
      f.context->rejectRequest=true;
      VARIANT value{}; value.vt=VT_I4; value.lVal=0;
      Success(conversion->SetValue(1,&value),"External mode with denied session");
      Check(conversion->writes==1 && conversion->reentrantWrites==0 && f.composition->ends==0,
            "Denied session wrote rollback during notification or discarded composition");
      TextServiceTestAccess::pump(*f.service.Get());
      Check(f.service->isChineseMode() && f.service->isFullWidthMode() &&
            conversion->value==(TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE) && f.document->text==L"\x3105",
            "Denied mode session failed to restore retained host mode"); }
    for (int kind=0;kind<3;++kind) {
      Fixture f(L"",false,false);
      if (kind==2) f.context->readOnly=true;
      else { auto* compartment=f.context->compartments->get(kind ? GUID_COMPARTMENT_EMPTYCONTEXT : GUID_COMPARTMENT_KEYBOARD_DISABLED);
        compartment->type=VT_I4; compartment->value=1; }
      BOOL eaten=TRUE;
      Success(f.service->OnTestKeyDown(f.context.Get(),VK_SHIFT,0,&eaten),"Disabled context test key");
      Check(!eaten,"Disabled context ate Shift test");
      Success(f.service->OnKeyDown(f.context.Get(),VK_SHIFT,0,&eaten),"Disabled context key");
      Check(!eaten,"Disabled context ate Shift");
      Check(!TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'a')) && f.context->requests==0,
            "Disabled context requested edit");
      Check(FAILED(f.service->showSymbols()),"Disabled context opened symbols"); }
    { Fixture f(L"",false,false);
      TextServiceTestAccess::fresh(*f.service.Get());
      TextServiceTestAccess::start(*f.service.Get(),"SmartMandarin",true,false);
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'1')) && f.document->text==L"\x3105",
            "Normal empty input field was treated as EMPTYCONTEXT"); }
    { Fixture f(L"",false,false);
      TextServiceTestAccess::fresh(*f.service.Get());
      TextServiceTestAccess::start(*f.service.Get(),"SmartMandarin",true,false);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      manager->context(nullptr);
      Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe before first field");
      VARIANT value{}; value.vt=VT_I4; value.lVal=0;
      Success(manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE)->SetValue(1,&value),"Host mode before field");
      Check(f.service->isChineseMode(),"No-context mode was not deferred");
      manager->context(f.context.Get());
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'a')) &&
            !f.service->isChineseMode() && f.document->text==L"a" && !TextServiceTestAccess::engineComposition(*f.service.Get()),
            "First field canceled posted host mode or used old Chinese state"); }
    std::cout<<"Host mode notification, owner fallback, UI thread focus and disabled/read-only context contracts passed\n";
}
void TestModeFailureAndCancellation() {
    for (int denied=0;denied<3;++denied) {
        Check(SelectInputMethod("SmartMandarin"),"Seed method rollback preference");
        Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
        auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
        auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
        auto* shared=manager->global->get(kSelectedInputMethodCompartment);
        open->type=conversion->type=shared->type=VT_I4;
        open->value=0; conversion->value=TF_CONVERSIONMODE_FULLSHAPE;
        shared->value=FindInputMethod("SmartMandarin")->menuId;
        const auto* engine=TextServiceTestAccess::engine(*f.service.Get());
        auto* rejected=denied==0 ? open : denied==1 ? conversion : shared;
        rejected->writeResult=E_ACCESSDENIED;
        Check(!f.service->selectInputMethod("TraditionalMandarin"),"Rejected method switch reported success");
        Check(f.service->effectiveInputMethod()=="SmartMandarin" &&
              TextServiceTestAccess::engine(*f.service.Get())==engine && ObservedInputMethod()=="SmartMandarin" &&
              !f.service->isChineseMode() && f.service->isFullWidthMode() && open->value==0 &&
              conversion->value==TF_CONVERSIONMODE_FULLSHAPE && shared->value==FindInputMethod("SmartMandarin")->menuId,
              "Rejected method switch left engine, preference, shared state or mode changed");
        rejected->writeResult=S_OK;
        Check(f.service->selectInputMethod("TraditionalMandarin") &&
              f.service->effectiveInputMethod()=="TraditionalMandarin" && ObservedInputMethod()=="TraditionalMandarin" &&
              f.service->isChineseMode() && f.service->isFullWidthMode() && open->value==1 &&
              shared->value==FindInputMethod("TraditionalMandarin")->menuId,"Method switch did not recover after write refusal");
    }
    Check(SelectInputMethod("SmartMandarin"),"Restore method after rollback tests");
    for (bool initialChinese : {false,true}) for (bool fromConversion : {false,true})
    for (bool contextChange : {false,true}) {
        const bool chinese=!initialChinese;
        Fixture f(L"\x3105",false,false);
        f.document->caret=static_cast<LONG>(f.document->text.size());
        TextServiceTestAccess::start(*f.service.Get(),"SmartMandarin",initialChinese,true);
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
        auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
        auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
        open->type=conversion->type=VT_I4; open->value=initialChinese ? 1 : 0;
        conversion->value=(initialChinese ? TF_CONVERSIONMODE_NATIVE : 0)|TF_CONVERSIONMODE_FULLSHAPE;
        Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe canceled host modes");
        VARIANT value{}; value.vt=VT_I4;
        value.lVal=fromConversion ? (chinese ? TF_CONVERSIONMODE_NATIVE : 0) : (chinese ? 1 : 0);
        Success((fromConversion ? conversion : open)->SetValue(1,&value),"Queue canceled host mode");
        Check(bool(f.context->pending) && f.service->isChineseMode()==initialChinese,"Host mode was not pending before cancellation");
        // Make the latest conversion differ from the first queued snapshot.
        if (fromConversion) {
            value.lVal=(chinese ? TF_CONVERSIONMODE_NATIVE : 0)|TF_CONVERSIONMODE_FULLSHAPE;
            Success(conversion->SetValue(1,&value),"Publish newer mode before cancellation");
        }
        auto newDocument=std::make_shared<Document>();
        ComPtr<Context> next; next.Attach(new Context(newDocument));
        ComPtr<ITfEditSession> stale;
        if (contextChange) {
            stale=f.context->pending; f.context->pending.Reset();
            manager->context(next.Get());
            Success(f.service->OnSetFocus(static_cast<ITfDocumentMgr*>(manager),nullptr),"Change field before host mode edit");
        } else {
            // TSF can release an accepted session without calling DoEditSession.
            f.context->pending.Reset();
        }
        // No message pump before the next key: it must resynchronize first.
        Check(TextServiceTestAccess::key(*f.service.Get(),contextChange ? next.Get() : f.context.Get(),Character(L'1')),
              "First key after canceled mode was not accepted");
        const std::wstring inserted=chinese ? L"\x3105" : L"\xFF11";
        Check((contextChange ? newDocument : f.document)->text==(contextChange ? inserted : L"\x3105"+inserted),
              "First key used old Chinese mode after cancellation");
        if (stale) Success(stale->DoEditSession(1),"Canceled old mode callback");
        f.context->drainAll();
        Check(f.service->isChineseMode()==chinese && f.service->isFullWidthMode() && open->value==(chinese ? 1 : 0) &&
              conversion->value==((chinese ? TF_CONVERSIONMODE_NATIVE : 0)|TF_CONVERSIONMODE_FULLSHAPE) &&
              TextServiceTestAccess::queued(*f.service.Get())==0 &&
              f.document->text==(contextChange ? L"\x3105" : L"\x3105"+inserted),
              "Stale mode callback changed the new mode or replayed text");
    }
    for (bool deactivate : {false,true}) {
        Fixture f(L"\x3105",false,false);
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
        auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
        conversion->type=VT_I4; conversion->value=TF_CONVERSIONMODE_NATIVE;
        Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe cancellation read/teardown test");
        VARIANT value{}; value.vt=VT_I4; value.lVal=0;
        Success(conversion->SetValue(1,&value),"Queue mode before read/teardown test");
        if (deactivate) {
            auto stale=f.context->pending; f.context->pending.Reset();
            Success(f.service->Deactivate(),"Deactivate with pending host mode");
            TextServiceTestAccess::pump(*f.service.Get());
            Success(stale->DoEditSession(1),"Stale mode after deactivation");
            Check(conversion->writes==1 && f.document->text==L"\x3105","Deactivation republished mode or replayed text");
        } else {
            conversion->readResult=E_ACCESSDENIED;
            f.context->pending.Reset();
            TextServiceTestAccess::pump(*f.service.Get());
            Check(f.service->isChineseMode() && conversion->writes==1,"Failed resync read invented or wrote a mode");
            conversion->readResult=S_OK;
            Success(f.service->OnSetThreadFocus(),"Retry canceled mode on thread focus");
            Check(!f.service->isChineseMode() && !f.service->isFullWidthMode(),"Failed resync read was not retried on focus");
        }
        f.context->drainAll();
    }
    std::cout<<"Method publication failure rollback and canceled host mode resynchronization passed\n";
}
void TestPersistentModeRecovery() {
    const LONG extra=TF_CONVERSIONMODE_ROMAN|TF_CONVERSIONMODE_SYMBOL;
    for (bool chinese : {false,true}) {
        Fixture f(L"",false,false); Fresh(f,"SmartMandarin",chinese,true);
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
        auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
        auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
        open->type=conversion->type=VT_I4; open->value=chinese ? 1 : 0;
        const LONG original=(chinese ? TF_CONVERSIONMODE_NATIVE : 0)|TF_CONVERSIONMODE_FULLSHAPE|extra;
        conversion->value=original;
        Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe persistent mode recovery");
        Type(f,L"1"); const auto text=f.document->text;
        const auto* engine=TextServiceTestAccess::engine(*f.service.Get());
        open->writeResults={S_OK,E_ACCESSDENIED}; open->writeResult=E_ACCESSDENIED;
        conversion->writeResult=E_ACCESSDENIED;
        f.service->toggleChineseMode();
        Check(f.service->isChineseMode()==chinese && f.service->isFullWidthMode() &&
              TextServiceTestAccess::engine(*f.service.Get())==engine && f.document->text==text &&
              open->value==(chinese ? 0 : 1) && conversion->value==original && TextServiceTestAccess::recovery(*f.service.Get()),
              "Failed write/rollback did not retain recovery target and engine/text");
        MSG message{}; int messages=0;
        while (messages<50 && PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) {
            TranslateMessage(&message); DispatchMessageW(&message); ++messages;
        }
        Check(messages<50 && open->attempts==3 && conversion->attempts==1 &&
              TextServiceTestAccess::recovery(*f.service.Get()),"Persistent denial reposted a retry loop or lost recovery");
        Success(f.service->OnSetThreadFocus(),"Retry recovery on focus while denied");
        Check(open->attempts==4 && TextServiceTestAccess::recovery(*f.service.Get()),"Focus failed to retry retained recovery once");
        open->writeResult=S_OK;
        // CONVERSION is still read-only, but already equals the retained value.
        Success(f.service->OnSetThreadFocus(),"Recover when rollback target is writable");
        Check(!TextServiceTestAccess::recovery(*f.service.Get()) && f.service->isChineseMode()==chinese &&
              open->value==(chinese ? 1 : 0) && conversion->value==original && conversion->attempts==1 &&
              f.document->text==text && open->reentrantWrites==0 && conversion->reentrantWrites==0,
              "Recovery failed, overwrote other conversion flags, echoed notification or replayed text");
    }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      conversion->type=VT_I4; conversion->value=TF_CONVERSIONMODE_FULLSHAPE;
      conversion->writeResult=E_ACCESSDENIED;
      ChineseModeWriteStatus status;
      Check(FAILED(WriteChineseMode(manager->compartments.Get(),1,true,&status)) &&
            status.partiallyWritten && status.rollback==E_UNEXPECTED && open->type==VT_I4 && open->value==1,
            "Unset OPENCLOSE rollback was silently reported or predefined compartment cleared");
      // Exercise the same unset-state failure through the service as well.
      open->type=VT_EMPTY;
      Check(!f.service->selectInputMethod("TraditionalMandarin") && TextServiceTestAccess::recovery(*f.service.Get()),
            "Unset rollback did not schedule logical recovery");
      TextServiceTestAccess::pump(*f.service.Get());
      Check(open->value==0 && !TextServiceTestAccess::recovery(*f.service.Get()),"Unset rollback failed to restore retained logical mode"); }
    { Check(SelectInputMethod("SmartMandarin"),"Seed method rollback recovery");
      Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      auto* shared=manager->global->get(kSelectedInputMethodCompartment);
      open->type=conversion->type=shared->type=VT_I4; open->value=0;
      conversion->value=TF_CONVERSIONMODE_FULLSHAPE|extra;
      shared->value=FindInputMethod("SmartMandarin")->menuId; shared->writeResult=E_ACCESSDENIED;
      open->writeResults={S_OK,E_ACCESSDENIED}; open->writeResult=E_ACCESSDENIED;
      const auto* engine=TextServiceTestAccess::engine(*f.service.Get());
      Check(!f.service->selectInputMethod("TraditionalMandarin") && !f.service->isChineseMode() &&
            f.service->effectiveInputMethod()=="SmartMandarin" && ObservedInputMethod()=="SmartMandarin" &&
            TextServiceTestAccess::engine(*f.service.Get())==engine && TextServiceTestAccess::recovery(*f.service.Get()),
            "Method rollback failure left new local mode/engine or lost recovery");
      open->writeResult=S_OK; TextServiceTestAccess::pump(*f.service.Get());
      Check(open->value==0 && conversion->value==(TF_CONVERSIONMODE_FULLSHAPE|extra) &&
            !TextServiceTestAccess::recovery(*f.service.Get()),"Method rollback did not recover both mode compartments"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",true,true);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      open->type=conversion->type=VT_I4; open->value=1;
      conversion->value=TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE;
      Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe denied host reconciliation");
      open->writeResult=E_ACCESSDENIED;
      VARIANT value{}; value.vt=VT_I4; value.lVal=extra;
      Success(conversion->SetValue(1,&value),"External mode with denied peer write");
      TextServiceTestAccess::pump(*f.service.Get());
      Check(!f.service->isChineseMode() && !f.service->isFullWidthMode() &&
            TextServiceTestAccess::recovery(*f.service.Get()),"Host peer write refusal lost recovery target");
      TextServiceTestAccess::pump(*f.service.Get());
      Check(TextServiceTestAccess::recovery(*f.service.Get()) && open->value==1 && conversion->value==extra,
            "Failed host restore discarded recovery or overwrote source");
      open->writeResult=S_OK;
      Check(!TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'a')) &&
            !TextServiceTestAccess::recovery(*f.service.Get()) && open->value==0 && conversion->value==extra,
            "Input did not recover failed host reconciliation before English pass-through"); }
    for (bool sameMode : {false,true}) {
        Fixture f(L"",false,false); Fresh(f,"SmartMandarin",true,true);
        auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
        auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
        auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
        open->type=conversion->type=VT_I4; open->value=1;
        conversion->value=TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE;
        Success(TextServiceTestAccess::modes(*f.service.Get()),"Subscribe newer host mode during recovery");
        open->writeResults={S_OK,E_ACCESSDENIED}; open->writeResult=E_ACCESSDENIED; conversion->writeResult=E_ACCESSDENIED;
        f.service->toggleChineseMode();
        Check(TextServiceTestAccess::recovery(*f.service.Get()),"Missing old recovery before host override");
        open->writeResult=conversion->writeResult=S_OK;
        VARIANT value{}; value.vt=VT_I4;
        value.lVal=sameMode ? TF_CONVERSIONMODE_NATIVE|TF_CONVERSIONMODE_FULLSHAPE : 0;
        Success(conversion->SetValue(1,&value),"New host mode supersedes recovery");
        TextServiceTestAccess::pump(*f.service.Get());
        Check(!TextServiceTestAccess::recovery(*f.service.Get()) && f.service->isChineseMode()==sameMode &&
              f.service->isFullWidthMode()==sameMode && open->value==(sameMode ? 1 : 0) && conversion->value==value.lVal,
              "Old recovery overwrote newer host state or ignored a matching logical notification");
    }
    { Fixture f(L"",false,false); Fresh(f);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* open=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_OPENCLOSE);
      auto* conversion=manager->compartments->get(GUID_COMPARTMENT_KEYBOARD_INPUTMODE_CONVERSION);
      open->type=VT_I4; open->value=1; conversion->type=VT_UI4; conversion->value=0;
      f.service->toggleChineseMode();
      Check(open->attempts==0 && conversion->attempts==0 && conversion->type==VT_UI4 &&
            TextServiceTestAccess::recovery(*f.service.Get()),"Unexpected compartment type was overwritten");
      Success(f.service->Deactivate(),"Deactivate persistent recovery");
      TextServiceTestAccess::pump(*f.service.Get());
      Check(!TextServiceTestAccess::recovery(*f.service.Get()) && open->attempts==0 && conversion->attempts==0,
            "Deactivation retained or executed recovery"); }
    std::cout<<"Persistent mode write/rollback recovery, bounded retries, unset/type safety and host override passed\n";
}
void TestTablePreviewSettings(bool simplex) {
    const std::string method=simplex ? "Generic-simplex-cin" : "Generic-cj-cin";
    const std::wstring radicals=simplex ? L"日" : L"竹大";
    const wchar_t* keys=simplex ? L"a" : L"hk";
    const auto path=SettingsDirectory()+L"\\com.polobread.chichi77-keykey.windows."+std::wstring(method.begin(),method.end())+L".plist";
    std::ifstream before(path,std::ios::binary);
    const std::string original{std::istreambuf_iterator<char>(before),std::istreambuf_iterator<char>()};
    before.close();
    { std::ofstream file(path,std::ios::binary);
      file<<"<plist><dict><key>ComposeWhileTyping</key><string>false</string>"
            "<key>PrefixCandidates</key><string>false</string>"
            "<key>RetainedText</key><string>private</string></dict></plist>"; }
    Check(SelectInputMethod(method.c_str()),"Select table for restricted preview sync");
    { Fixture f(L"",false,false); Fresh(f,method);
      TextServiceTestAccess::tableSettings(*f.service.Get(),true);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* published=manager->global->get(TableSettingsGuid(simplex));
      SharedTableSettings state;
      Success(state.connect(manager,TableSettingsGuid(simplex)),"Connect Cangjie contract test");
      const auto unchanged=EngineSettingsSignature(method);
      for (LONG invalid : {0L,0x108L,0x105L,-1L}) {
          published->type=VT_I4; published->value=invalid;
          Check(!state.read(),"Malformed Cangjie snapshot accepted");
          f.service->syncInputMethod();
          Check(EngineSettingsSignature(method)==unchanged && published->attempts==0,
                "Invalid snapshot changed private preferences or published restricted defaults");
      }
      published->type=VT_UI4; published->value=0x103;
      Check(!state.read(),"Wrong snapshot type accepted");
      published->type=VT_EMPTY;
      f.service->syncInputMethod();
      Check(EngineSettingsSignature(method)==unchanged,"Unset snapshot lost local settings");
      Type(f,keys);
      Check(f.document->text==radicals && !TextServiceTestAccess::candidateActive(*f.service.Get()),
            "Disabled preview baseline changed");
      published->type=VT_I4; published->value=TablePreviewSettings{true,!simplex,false}.encoded();
      f.document->failWrite=true;
      f.service->syncInputMethod();
      Check(f.document->text==radicals && TextServiceTestAccess::engineComposition(*f.service.Get()),
            "Rejected settings boundary lost old radicals");
      f.document->failWrite=false;
      f.service->syncInputMethod(); f.context->drainAll();
      Check(f.document->text==radicals && !TextServiceTestAccess::engineComposition(*f.service.Get()),
            "Preview sync failed to preserve/finish old composition");
      Type(f,keys);
      Check(f.document->text==radicals+radicals && TextServiceTestAccess::candidateActive(*f.service.Get()),
            "Restricted TSF did not show candidates after settings synchronization");
      Check(EngineSettingsSignature(method).find("private")!=std::string::npos && published->attempts==0,
            "Restricted sync lost unrelated settings or overwrote the shared snapshot");
      const auto revision=EngineSettingsSignature(method);
      f.service->syncInputMethod();
      Check(EngineSettingsSignature(method)==revision && f.document->text==radicals+radicals &&
            TextServiceTestAccess::engineComposition(*f.service.Get()),"Unchanged settings disturbed active composition");
      published->value=TablePreviewSettings{false,!simplex,true}.encoded();
      f.service->syncInputMethod(); f.context->drainAll();
      Type(f,keys);
      Check(f.document->text==radicals+radicals+radicals && !TextServiceTestAccess::candidateActive(*f.service.Get()),
            "Restricted TSF did not disable preview without losing radicals");
      TextServiceTestAccess::tableSettings(*f.service.Get(),false);
      f.service->syncInputMethod();
      Check(state.read() && state.read()->encoded()==LoadTablePreviewSettings(simplex).encoded(),
            "Desktop did not publish saved candidate settings");
    }
    { std::ofstream restore(path,std::ios::binary); restore<<original; }
    std::cout<<method<<" restricted settings, malformed/unset snapshots and ordered composition boundaries passed\n";
}

void TestHiddenSharedMethod() {
    Check(SelectInputMethod("Generic-cj-cin"),"Seed hidden shared Cangjie selection");
    const auto path=LoaderPreferencesPath();
    std::ifstream input(path,std::ios::binary);
    const std::string original{std::istreambuf_iterator<char>(input),std::istreambuf_iterator<char>()};
    input.close();
    { Fixture f(L"",false,false); Fresh(f,"Generic-cj-cin");
      TextServiceTestAccess::tableSettings(*f.service.Get(),true);
      auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
      auto* selected=manager->global->get(kSelectedInputMethodCompartment);
      selected->type=VT_I4; selected->value=FindInputMethod("Generic-cj-cin")->menuId;
      Type(f,L"hk");
      { std::ofstream file(path,std::ios::binary);
        file<<"<plist><dict><key>PrimaryInputMethod</key><string>Generic-cj-cin</string>"
              "<key>ModulesSuppressedFromUI</key><array><string>Generic-cj-cin</string>"
              "<string>TraditionalMandarin</string><string>SmartMandarin</string></array></dict></plist>"; }
      f.service->syncInputMethod(); f.context->drainAll();
      Check(f.service->effectiveInputMethod()=="Generic-simplex-cin" && f.document->text==L"竹大" &&
            !TextServiceTestAccess::engineComposition(*f.service.Get()) &&
            selected->value==FindInputMethod("Generic-simplex-cin")->menuId,
            "Hidden shared method survived or fallback lost original radicals");
    }
    { std::ofstream restore(path,std::ios::binary); restore<<original; }
}

void TestControlledBoundaries() {
    const auto settings=SmartMandarinPreferencesPath();
    std::ifstream before(settings,std::ios::binary);
    const std::string original{std::istreambuf_iterator<char>(before),std::istreambuf_iterator<char>()};
    before.close();
    Check(SelectInputMethod("Generic-cj-cin"),"Select non-Smart global method");
    {
        std::ofstream file(settings,std::ios::binary);
        file<<"<plist><dict><key>KeyboardLayout</key><string>Hsu</string>"
              "<key>ShowCandidateListWithSpace</key><string>true</string></dict></plist>";
    }
    auto controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
    Check(controlled && controlled->ready(),"Controlled non-primary creation");
    const auto* layout=Formosa::Mandarin::BopomofoKeyboardLayout::LayoutForName("Hsu");
    const auto reading=Formosa::Mandarin::BopomofoSyllable::FromComposedString("ㄋㄧˇ");
    for (char key : layout->keySequenceFromSyllable(reading))
        Check(controlled->handleKey(Character(key)).handled,"Controlled new method adopted stale keyboard layout");
    const auto choices=controlled->handleKey(Character(L' '));
    Check(choices.candidatesVisible && choices.candidates.size()==8 && choices.candidates[0].selectionKey==L"a" &&
          ObservedInputMethod()=="Generic-cj-cin","Named method config not loaded before activate");
    controlled.reset();
    { std::ofstream restore(settings,std::ios::binary); restore<<original; }

    Check(SelectInputMethod("SmartMandarin"),"Same-timestamp primary method");
    { std::ofstream file(settings,std::ios::binary);
      file<<"<plist><dict><key>KeyboardLayout</key><string>Standard</string>"
            "<key>ShowCandidateListWithSpace</key><string>true</string></dict></plist>"; }
    controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
    Check(controlled && controlled->ready(),"Load same-timestamp baseline"); controlled.reset();
    const auto timestamp=std::filesystem::last_write_time(settings);
    { std::ofstream file(settings,std::ios::binary);
      file<<"<plist><dict><key>KeyboardLayout</key><string>Hsu</string>"
            "<key>ShowCandidateListWithSpace</key><string>true</string></dict></plist>"; }
    std::filesystem::last_write_time(settings,timestamp);
    Check(std::filesystem::last_write_time(settings)==timestamp,"Same-timestamp test precondition");
    controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
    Check(controlled && controlled->ready(),"Same-timestamp controlled creation");
    for (char key : layout->keySequenceFromSyllable(reading))
        Check(controlled->handleKey(Character(key)).handled,"Same-timestamp layout reading");
    const auto sameTimestampChoices=controlled->handleKey(Character(L' '));
    Check(sameTimestampChoices.candidatesVisible && sameTimestampChoices.candidates.size()==8 &&
          sameTimestampChoices.candidates[0].selectionKey==L"a","Changed setting content was acknowledged without load");
    controlled.reset();
    { std::ofstream restore(settings,std::ios::binary); restore<<original; }

    // Exercise the settings C ABI and observable learning, not the retired SQL schema.
    wchar_t executable[32768]{};
    Check(GetModuleFileNameW(nullptr,executable,32768)!=0,"Learning fixture executable path");
    const auto model=std::filesystem::path(executable).parent_path()/L"Databases/KeyKey.db";
    GuanyinmaWindowsUserData data(model.wstring());
    Check(data.resetLearning(),"Clear isolated Guanyinma learning baseline");
    Check(data.save({0,L"快樂樂曲",L"ㄎㄨㄞˋ,ㄌㄜˋ,ㄩㄝˋ,ㄑㄩˇ"}),"Guanyinma custom phrase fixture");
    { std::ofstream file(settings,std::ios::binary);
      file<<"<plist><dict><key>KeyboardLayout</key><string>Standard</string>"
            "<key>ShowCandidateListWithSpace</key><string>true</string></dict></plist>"; }
    const auto typeReading=[](KeyKeyEngineSession& session) {
        EngineResult result;
        for (wchar_t key : std::wstring(L"su3")) result=session.handleKey(Character(key));
        return result;
    };
    controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
    Check(controlled && controlled->ready(),"Learning baseline controlled create");
    Check(typeReading(*controlled).compositionText==L"你","Unlearned Guanyinma first candidate");
    const auto candidates=controlled->handleKey(Special(VK_DOWN));
    const auto learned=std::find_if(candidates.candidates.begin(),candidates.candidates.end(),
        [](const auto& candidate) { return candidate.text==L"妳"; });
    Check(candidates.candidatesVisible && learned!=candidates.candidates.end() &&
          learned->selectionKey.size()==1,"Guanyinma learning candidate available");
    Check(controlled->handleKey(Character(learned->selectionKey[0])).compositionText==L"妳",
          "Guanyinma explicit candidate selection");
    Check(controlled->handleKey(Special(VK_RETURN)).committedText==L"妳","Commit learned Guanyinma candidate");
    controlled.reset();
    controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
    Check(controlled && controlled->ready() && typeReading(*controlled).compositionText==L"妳",
          "Positive control did not persist Guanyinma learning");
    Check(SelectInputMethod("Generic-cj-cin"),"Retire Smart while non-primary");
    BeginOrderedEngineInput();
    Check(data.resetLearning(),"Reset learning through Guanyinma settings API");
    controlled.reset(); EndOrderedEngineInput();
    for (int reopen=0;reopen<2;++reopen) {
        controlled=KeyKeyEngineSession::CreateControlled("SmartMandarin");
        Check(controlled && controlled->ready() && typeReading(*controlled).compositionText==L"你",
              "Controlled non-primary retirement resurrected reset Guanyinma learning");
        controlled.reset();
    }
    GuanyinmaWindowsUserData reopened(model.wstring());
    const auto phrases=reopened.load();
    Check(std::any_of(phrases.begin(),phrases.end(),[](const auto& phrase) {
        return phrase.text==L"快樂樂曲" && phrase.reading==L"ㄎㄨㄞˋ,ㄌㄜˋ,ㄩㄝˋ,ㄑㄩˇ";
    }),"Guanyinma learning reset removed the custom phrase");
    Check(!std::filesystem::exists(std::filesystem::path(SettingsDirectory())/L"SmartMandarinUserData.db"),
          "Guanyinma learning test opened the retired writable store");
    { std::ofstream restore(settings,std::ios::binary); restore<<original; }
    std::cout<<"Controlled named config before activation, same-timestamp content reload and non-primary learning-reset retirement passed\n";
}
void TestHostCaretBeforeInput() {
    // Deliberately do not send OnEndEdit: native hosts need not notify before
    // the next key. Use the real Windows engine and the ordered edit session.
    { Fixture f(L"",false,false); Fresh(f); f.context->reuseSelection=true; Type(f,L"su3cl3");
      f.document->caret=1; Type(f,L"a");
      Check(f.document->text==L"你ㄇ好" && f.document->caret==2,
            "Host caret inside composition was overwritten by the old engine cursor"); }
    { Fixture f(L"",false,false); Fresh(f);
      f.document->text=L"\U0001F600 "; f.document->caret=3; Type(f,L"su3cl3");
      f.document->caret=4; Type(f,L"a");
      Check(f.document->text==L"\U0001F600 你ㄇ好","Host cursor counted committed UTF-16 prefix as readings"); }
    { Fixture f(L"",false,false); Fresh(f);
      f.document->text=L"x "; f.document->caret=2; Type(f,L"su3cl3");
      f.document->caret=0; Type(f,L"a");
      Check(f.document->text==L"ㄇx 你好" && f.document->caret==1,
            "Outside host caret received old composition or moved to its tail"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl");
      const auto visible=f.document->text;
      f.document->caret=0; Type(f,L"a");
      Check(f.document->text==L"ㄇ"+visible,"Unsafe pending reading was lost or replayed"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      f.document->text=L"您好"; Type(f,L"a");
      Check(f.document->text==L"您好ㄇ","External host edit was replaced by stale engine text"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_DOWN)),"Open candidates before host caret");
      f.document->caret=1; Type(f,L"2");
      Check(f.document->text==L"你ㄉ好" && !TextServiceTestAccess::candidateActive(*f.service.Get()),
            "Host caret movement reused old candidate selection"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      f.document->failSelection=true; Type(f,L"a");
      Check(TextServiceTestAccess::retained(*f.service.Get()),"Retain a processed key after host caret rejection");
      f.document->failSelection=false; Type(f,L"j");
      Check(f.document->text==L"你好ㄇㄨ","Retry mistook its own failed caret for an external move or replayed a key"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      f.document->failSelection=true; Type(f,L"a");
      const auto visible=f.document->text;
      f.document->caret=0; f.document->failSelection=false; Type(f,L"j");
      Check(f.document->text==L"ㄨ"+visible && !TextServiceTestAccess::retained(*f.service.Get()),
            "Pending old result overrode a moved host caret or replayed its accepted key"); }
    for (bool commit : {false,true}) { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      f.document->afterWrite=[&] { f.service->OnSetFocus(FALSE); };
      Type(f,commit ? L"\r" : L"a");
      Check(!TextServiceTestAccess::retained(*f.service.Get()) &&
            !TextServiceTestAccess::composition(*f.service.Get()) &&
            !TextServiceTestAccess::candidateActive(*f.service.Get()),
            "Reentrant focus loss republished a retired result");
      auto document=std::make_shared<Document>(); ComPtr<Context> other; other.Attach(new Context(document));
      Check(TextServiceTestAccess::key(*f.service.Get(),other.Get(),Character(L'j')) && document->text==L"ㄨ",
            "Reentrant write replayed old text into another context"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      f.document->afterWrite=[&] { f.context->afterReadSelection=[&] { f.service->Deactivate(); }; };
      Type(f,L"a");
      Check(f.document->text==L"你好ㄇ" && f.document->caret==2 &&
            !TextServiceTestAccess::composition(*f.service.Get()),
            "Post-write selection query changed the caret after reentrant deactivation"); }
    std::cout<<"Host caret without OnEndEdit: inside/outside, prefix, pending reading, external edit, candidates and retained results passed\n";
}

void TestInterruptedReadingResume() {
    const auto interrupt=[](Fixture& f) {
        auto* composition=TextServiceTestAccess::composition(*f.service.Get());
        Check(composition!=nullptr,"Interrupt original composition");
        Success(composition->EndComposition(1),"Host ends interrupted composition");
        Success(f.service->OnSetFocus(nullptr,nullptr),"Host leaves original document");
        Success(TextServiceTestAccess::track(*f.service.Get(),f.context.Get()),"Return original context");
    };
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      auto document=std::make_shared<Document>(); ComPtr<Context> prompt; prompt.Attach(new Context(document));
      for (auto c:std::wstring(L"su3cl3\r")) Check(TextServiceTestAccess::key(*f.service.Get(),prompt.Get(),Character(c)),"Prompt input");
      Check(document->text==L"你好" && f.document->text==L"你ㄏㄠ","Prompt mixed original reading");
      Type(f,L"3");
      Check(f.document->text==L"你好" && document->text==L"你好","Returned tone failed to resume original engine or duplicated text"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_BACK)),"Resume with Backspace");
      Check(f.document->text==L"你ㄏ","Returned Backspace edited committed text instead of pending reading"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      f.document->text=L"你ㄏX"; Type(f,L"3");
      Check(f.document->text==L"你ㄏXˇ","Resume overwrote externally modified original text"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      f.document->caret=0; Type(f,L"3");
      Check(f.document->text==L"ˇ你ㄏㄠ","Resume followed a changed host caret"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl");
      Success(TextServiceTestAccess::composition(*f.service.Get())->EndComposition(1),"Host finishes without leaving field");
      Type(f,L"3");
      Check(f.document->text==L"你ㄏㄠˇ","Ordinary host termination unexpectedly resumed without interruption"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      f.service->toggleChineseMode(); f.service->toggleChineseMode(); Type(f,L"3");
      Check(f.document->text==L"你ㄏㄠˇ","Explicit mode change revived a suspended reading"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      f.context->afterStart=[&] { f.service->OnSetFocus(FALSE); };
      TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'3'));
      Check(f.document->text==L"你ㄏㄠ" && !TextServiceTestAccess::composition(*f.service.Get()),
            "Reentrant resume start republished a cancelled composition"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl"); interrupt(f);
      f.context->afterReadSelection=[&] { f.service->Deactivate(); };
      TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'3'));
      Check(f.document->text==L"你ㄏㄠ" && !TextServiceTestAccess::composition(*f.service.Get()) &&
            !TextServiceTestAccess::retained(*f.service.Get()),
            "Reentrant selection query reused a retired suspended input"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl");
      f.context->afterStatus=[&] { f.service->Deactivate(); };
      Success(TextServiceTestAccess::composition(*f.service.Get())->EndComposition(1),"Reentrant suspension status");
      Check(f.document->text==L"你ㄏㄠ" && !TextServiceTestAccess::composition(*f.service.Get()) &&
            !TextServiceTestAccess::engineComposition(*f.service.Get()),
            "Suspension query resurrected an engine after deactivation"); }
    std::cout<<"Interrupted reading: isolated prompt, returned tone/Backspace, changed text/caret, explicit termination/mode passed\n";
}

void TestOrderedInput() {
    const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/std::to_string(GetCurrentProcessId());
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
    TestHostCaretBeforeInput();
    TestInterruptedReadingResume();
    { Fixture f(L"",false,false); Fresh(f);
      f.context->rejectComposition=true;
      Check(!TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'1')),"Refused StartComposition must leave sync key uneaten");
      Check(f.document->text.empty() && !TextServiceTestAccess::engineComposition(*f.service.Get()) &&
            !TextServiceTestAccess::composition(*f.service.Get()),"S_OK/null composition must not mutate engine or crash");
      f.context->rejectComposition=false; Type(f,L"1");
      Check(f.document->text==L"\x3105","First accepted reading was duplicated/lost after refusal"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      f.context->queue=true; f.context->rejectSync=true;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'1')),"Queue first fullwidth key");
      f.context->rejectSync=false;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'2')),"Queue next key behind async");
      Check(f.document->text.empty() && f.context->requests==2,"Second sync key overtook queued first key");
      f.context->drainAll(); Check(f.document->text==L"\xFF11\xFF12","Fullwidth keys must commit in arrival order"); }
    { Fixture f(L"",false,false); Fresh(f);
      f.context->queue=true; f.context->rejectSync=true;
      Type(f,L"1"); f.service->toggleChineseMode();
      Check(f.service->isChineseMode(),"Queued switch changed mode before commit");
      Check(TextServiceTestAccess::wants(*f.service.Get(),Character(L'a')),"Pending halfwidth English must reserve printable input");
      Type(f,L"ab");
      Check(!TextServiceTestAccess::wants(*f.service.Get(),Special(VK_LEFT)),"Pending navigation must remain with host");
      auto shortcut=Character(L'c'); shortcut.control=true;
      Check(!TextServiceTestAccess::wants(*f.service.Get(),shortcut),"Pending shortcut swallowed");
      f.context->drainAll();
      Check(f.document->text==L"\x3105" L"ab" && !f.service->isChineseMode() && !TextServiceTestAccess::engineComposition(*f.service.Get()),
            "Pending key/switch/halfwidth English keys lost text or order"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      Check(f.service->selectInputMethod("TraditionalMandarin"),"Queue English to Chinese");
      Type(f,L"1"); f.context->drainAll();
      Check(f.document->text==L"\xFF11\x3105" && f.service->isChineseMode() && f.service->effectiveInputMethod()=="TraditionalMandarin",
            "English to Chinese first key used previous mode"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      f.document->failSelection=true;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Character(L'1')),"Written sync key must stay consumed");
      Check(f.document->text==L"\xFF11" && TextServiceTestAccess::retained(*f.service.Get()),"Failed post-write caret must retain stage");
      f.document->failSelection=false; Type(f,L"2");
      Check(f.document->text==L"\xFF11\xFF12" && f.document->insertions.size()==2,"Caret retry inserted the first key twice"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"1");
      const auto original=f.document->text;
      f.document->failWrite=true;
      Check(!f.service->selectInputMethod("TraditionalMandarin"),"Rejected mode commit should report failure");
      Check(f.service->effectiveInputMethod()=="SmartMandarin" && f.service->isChineseMode() &&
            TextServiceTestAccess::engineComposition(*f.service.Get()) && f.document->text==original,"Failed switch discarded original mode/text/engine");
      f.document->failWrite=false; Check(f.service->selectInputMethod("TraditionalMandarin"),"Retry mode switch");
      Check(f.document->text==original && !TextServiceTestAccess::engineComposition(*f.service.Get()),"Successful retry lost or duplicated old reading"); }
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"1");
      f.context->queue=true; f.context->rejectSync=true;
      Check(f.service->selectInputMethod("TraditionalMandarin") && TextServiceTestAccess::pending(*f.service.Get()),"Mode commit pending token");
      f.context->pending.Reset();
      Check(!TextServiceTestAccess::pending(*f.service.Get()) && TextServiceTestAccess::queued(*f.service.Get())==0 &&
            f.service->effectiveInputMethod()=="SmartMandarin" && f.document->text==L"\x3105","Cancelled session latched mode or discarded visible input");
      auto otherDoc=std::make_shared<Document>(); ComPtr<Context> other; other.Attach(new Context(otherDoc));
      Check(TextServiceTestAccess::key(*f.service.Get(),other.Get(),Character(L'1')),"Cancelled mode commit blocked new context");
      Check(otherDoc->text==L"\x3105","Old reading was replayed into new context"); f.context->drainAll(); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      auto stale=f.context->pending; f.context->pending.Reset(); TextServiceTestAccess::cancel(*f.service.Get());
      Type(f,L"2"); const auto count=TextServiceTestAccess::queued(*f.service.Get());
      Success(stale->DoEditSession(1),"Stale edit callback");
      Check(TextServiceTestAccess::queued(*f.service.Get())==count && f.document->text.empty(),"Stale callback affected new token");
      f.context->drainAll(); Check(f.document->text==L"\xFF12","New token failed after stale completion");
      Success(stale->DoEditSession(1),"Duplicate stale callback"); Check(f.document->text==L"\xFF12","Duplicate callback wrote old input"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      SelectionEdit record; f.document->caret=0;
      Success(f.service->OnEndEdit(f.context.Get(),1,&record),"Host selection change"); f.context->drainAll();
      Check(f.document->text.empty() && TextServiceTestAccess::queued(*f.service.Get())==0,"Deferred key followed host caret movement"); }
    { Fixture f(L"",false,false); Fresh(f); f.context->queue=true; f.context->rejectSync=true;
      Type(f,L"1"); Check(f.service->selectInputMethod("Generic-cj-cin"),"Fast switch A to B");
      f.service->toggleChineseMode(); Type(f,L"a"); f.context->drainAll();
      Check(f.document->text==L"\x3105" L"a" && !f.service->isChineseMode() && f.service->effectiveInputMethod()=="Generic-cj-cin",
            "Fast A/B/English switch took snapshot before preceding key"); }
    { Check(SelectInputMethod("SmartMandarin"),"Seed observed method");
      Fixture f(L"",false,false); Fresh(f);
      ComPtr<FocusManager> manager; manager.Attach(new FocusManager(f.context.Get()));
      TextServiceTestAccess::manager(*f.service.Get(),manager.Get());
      f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      Check(f.service->selectInputMethod("Generic-cj-cin"),"Queue explicit method before observation");
      f.service->syncInputMethod(); f.service->syncInputMethod();
      Check(TextServiceTestAccess::queued(*f.service.Get())==2,"Focus/key observation undid pending explicit method");
      f.context->drainAll();
      Check(f.service->effectiveInputMethod()=="Generic-cj-cin" && f.document->text==L"\x3105",
            "Observed old profile reverted queued method or lost original reading"); }
    { Check(SelectInputMethod("SmartMandarin"),"Seed English method");
      Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false);
      ComPtr<FocusManager> manager; manager.Attach(new FocusManager(f.context.Get()));
      TextServiceTestAccess::manager(*f.service.Get(),manager.Get());
      Success(f.service->OnSetFocus(TRUE),"Observe idle English focus");
      Check(!f.service->isChineseMode(),"Observation switched live English mode to Chinese"); }
    { Fixture f(L"",false,false); Fresh(f); f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      Check(SelectInputMethod("Generic-cj-cin"),"Other service changes method");
      f.context->drainAll(); Check(f.document->text==L"\x3105","Pending method-pinned key adopted global table method"); }
    { Fixture f(L"",false,false); Fresh(f); f.context->queue=true; f.context->rejectSync=true;
      f.context->rejectComposition=true; Type(f,L"1"); f.context->drain();
      Check(f.document->text.empty() && !TextServiceTestAccess::engineComposition(*f.service.Get()) &&
            TextServiceTestAccess::queued(*f.service.Get())==1,"Async host refusal lost accepted key or mutated engine");
      f.context->rejectComposition=false; Type(f,L"j"); f.context->drainAll();
      Check(f.document->text==L"\x3105\x3128","Retried async refusal duplicated/lost reading keys"); }
    { Fixture f(L"",false,false); Fresh(f,"SmartMandarin",false,true);
      ComPtr<FocusManager> manager; manager.Attach(new FocusManager(f.context.Get()));
      TextServiceTestAccess::manager(*f.service.Get(),manager.Get());
      f.context->queue=true; f.context->rejectSync=true; Type(f,L"1");
      Check(TextServiceTestAccess::symbol(*f.service.Get(),f.context.Get(),L"\x2764\xFE0F"),"Queue symbol behind key");
      Type(f,L"2"); f.context->drainAll();
      Check(f.document->text==L"\xFF11\x2764\xFE0F\xFF12","Symbol commit overtook or lost neighboring keys"); }

    size_t switches=0;
    for (int source=0;source<5;++source) for (int target=0;target<5;++target) if (source!=target) {
        for (int state=0;state<(source==4 ? 1 : 4);++state) {
            const std::string method=source==4 ? "SmartMandarin" : kInputMethods[source].identifier;
            Fixture f(L"",false,false); Fresh(f,method,source!=4);
            if (state==1) Type(f,IsTableInputMethod(method)?L"a":L"1");
            if (state==2) {
                if (method=="SmartMandarin") Type(f,L"su3cl3");
                else { Type(f,IsTableInputMethod(method)?L"ab ":L"1j4"); Type(f,L"1"); }
                Check(!f.document->text.empty(),"Existing Chinese text sample empty");
                Type(f,IsTableInputMethod(method)?L"a":L"1");
            }
            if (state==3) {
                Type(f,IsTableInputMethod(method)?L"ab ":L"1u3");
                if (method=="SmartMandarin") Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_DOWN)),"Open Smart candidates");
                Check(TextServiceTestAccess::candidateActive(*f.service.Get()),"Source candidates not open");
            }
            const auto original=f.document->text;
            if (target==4) f.service->toggleChineseMode();
            else Check(f.service->selectInputMethod(kInputMethods[target].identifier),"Directed switch rejected");
            Check(f.document->text==original && !TextServiceTestAccess::engineComposition(*f.service.Get()) &&
                  !TextServiceTestAccess::candidateActive(*f.service.Get()) && f.service->isChineseMode()==(target!=4),
                  "Directed switch discarded/duplicated source text or left input state");
            if (target!=4) Check(f.service->effectiveInputMethod()==kInputMethods[target].identifier,"Directed switch wrong effective method");
            ++switches;
        }
    }
    Check(switches==68,"Applicable directed switching matrix coverage changed");
    { Fixture f(L"",false,false); Fresh(f); Type(f,L"su3cl3");
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_LEFT)),"Sentence cursor left");
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_DOWN)),"Sentence candidates"); Type(f,L"2");
      const auto selected=f.document->text; f.service->toggleChineseMode();
      Check(f.document->text==selected && !f.service->isChineseMode(),"Selected candidate/mid-sentence switch lost visible text"); }
    std::cout << "Ordered TSF input: 20 directed mode pairs / 68 applicable states plus refusal, cancellation, FIFO, caret retry and stale callbacks passed\n";
    TestControlledBoundaries();
    TestTablePreviewSettings(false);
    TestTablePreviewSettings(true);
    TestHiddenSharedMethod();
}

void PumpSymbolMessages() {
    MSG message{};
    while (PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) { TranslateMessage(&message); DispatchMessageW(&message); }
}

void FocusSymbolWindow(HWND window) {
    const DWORD foregroundThread=GetWindowThreadProcessId(GetForegroundWindow(),nullptr);
    const bool attached=foregroundThread!=GetCurrentThreadId() &&
        AttachThreadInput(GetCurrentThreadId(),foregroundThread,TRUE);
    SetForegroundWindow(window);
    SetActiveWindow(window);
    SetFocus(window);
    if (attached) AttachThreadInput(GetCurrentThreadId(),foregroundThread,FALSE);
    PumpSymbolMessages();
    if (GetForegroundWindow()!=window)
        throw std::runtime_error("Symbol test requires an interactive foreground desktop");
}

void ForegroundSymbolHost(Fixture& f) {
    f.context->view.Attach(new LayoutView);
    ShowWindow(f.context->view->owner,SW_SHOWNORMAL);
    FocusSymbolWindow(f.context->view->owner);
    f.service->OnSetThreadFocus();
}

int SymbolReceiver(const char* readyName) {
    Fixture f(L"",false,false); Fresh(f); ForegroundSymbolHost(f);
    const HANDLE ready=OpenEventA(EVENT_MODIFY_STATE,FALSE,readyName);
    Check(ready!=nullptr,"Open cross-process symbol ready event");
    // Opening from a second host must reuse the visible palette.
    Success(f.service->showSymbols(),"Reuse palette in receiver");
    SetEvent(ready); CloseHandle(ready);
    const auto until=GetTickCount64()+8000;
    while (f.document->insertions.size()<3 && GetTickCount64()<until) {
        MsgWaitForMultipleObjects(0,nullptr,FALSE,50,QS_ALLINPUT);
        PumpSymbolMessages();
        f.context->drainAll();
    }
    const auto& items=BuiltinSymbolCategories().front().items;
    Check(f.document->text==items[0].text+items[1].text+items[0].text && f.document->insertions.size()==3 &&
        SymbolPanel::visibleWindow(),"Cross-process symbols must insert in order and retain the palette");
    return 0;
}

void TestSymbolWorkerThread() {
    Fixture root(L"",false,false); Fresh(root); ForegroundSymbolHost(root);
    const HWND owner=root.context->view->owner;
    const DWORD ownerThread=GetCurrentThreadId();
    root.service->OnSetFocus(FALSE);
    const auto symbol=BuiltinSymbolCategories().front().items.front().text;
    HANDLE ready=CreateEventW(nullptr,TRUE,FALSE,nullptr), done=CreateEventW(nullptr,TRUE,FALSE,nullptr);
    Check(ready && done,"Worker routing events");
    std::atomic<bool> stop{false},received{false},failed{false};
    std::string error;
    std::thread worker([&] {
        try {
            Fixture editor(L"",false,false); Fresh(editor);
            editor.context->view.Attach(new LayoutView);
            Check(AttachThreadInput(GetCurrentThreadId(),ownerThread,TRUE)!=FALSE,"Attach editor input queue");
            HWND edit=CreateWindowExW(0,L"EDIT",L"",WS_CHILD|WS_VISIBLE,0,0,100,40,owner,nullptr,g_module,nullptr);
            Check(edit!=nullptr,"Worker editor window");
            SetFocus(edit);
            Check(GetFocus()==edit,"Focus worker editor");
            editor.service->OnSetThreadFocus();
            SetEvent(ready);
            while (!stop) {
                PumpSymbolMessages(); editor.context->drainAll();
                if (editor.document->text==symbol) received=true;
                Sleep(1);
            }
            DestroyWindow(edit);
            AttachThreadInput(GetCurrentThreadId(),ownerThread,FALSE);
        } catch (const std::exception& exception) { error=exception.what(); failed=true; SetEvent(ready); }
        SetEvent(done);
    });
    struct Cleanup {
        std::atomic<bool>& stop; std::thread& worker; HANDLE ready,done;
        ~Cleanup() {
            stop=true;
            while (WaitForSingleObject(done,0)!=WAIT_OBJECT_0) { PumpSymbolMessages(); Sleep(1); }
            worker.join(); CloseHandle(ready); CloseHandle(done);
        }
    } cleanup{stop,worker,ready,done};
    const auto until=GetTickCount64()+5000;
    while (WaitForSingleObject(ready,0)!=WAIT_OBJECT_0 && GetTickCount64()<until) { PumpSymbolMessages(); Sleep(1); }
    Check(!failed,error.c_str());
    Check(WaitForSingleObject(ready,0)==WAIT_OBJECT_0,"Worker editor ready timeout");
    GUITHREADINFO info{sizeof(info)};
    Check(GetGUIThreadInfo(ownerThread,&info)!=FALSE && info.hwndFocus &&
        GetWindowThreadProcessId(info.hwndFocus,nullptr)!=ownerThread,"Fixture must focus a different UI thread");
    Check(TextServiceTestAccess::routeSymbol(*root.service.Get(),symbol),"Foreground root thread hid worker TSF target");
    const auto insertedUntil=GetTickCount64()+2000;
    while (!received && GetTickCount64()<insertedUntil) { PumpSymbolMessages(); Sleep(1); }
    Check(received,"Symbol did not reach focused worker editor");
    std::cout << "Foreground top-level and focused editor on separate UI threads routed once\n";
}
void TestSymbolPaletteRouting() {
    Fixture f(L"",false,false); Fresh(f); ForegroundSymbolHost(f);
    auto* manager=static_cast<FocusManager*>(f.serviceManager.Get());
    const auto& symbol=BuiltinSymbolCategories().front().items.front().text;
    const auto show=[&] { Success(f.service->showSymbols(),"Show persistent symbol palette");
        Check(SymbolPanel::visibleWindow()!=nullptr,"Persistent palette missing"); };
    show(); const HWND palette=SymbolPanel::visibleWindow();
    const auto refresh=[&] { SendMessageW(palette,WM_TIMER,1,0); };
    const auto buttonsEnabled=[&] { return IsWindowEnabled(GetDlgItem(GetDlgItem(GetDlgItem(palette,10),11),100))!=FALSE; };
    refresh(); Check(buttonsEnabled(),"Focused writable TSF context must enable symbols");
    Check(GetWindow(palette,GW_OWNER)==TextServiceTestAccess::symbolDispatch(*f.service.Get()),
        "Palette must have an independent owner");
    const HWND active=GetActiveWindow(), focus=GetFocus();
    manager->context(nullptr);
    f.service->OnSetFocus(static_cast<ITfDocumentMgr*>(nullptr),static_cast<ITfDocumentMgr*>(manager));
    f.service->OnSetFocus(FALSE);
    refresh(); Check(!buttonsEnabled(),"Non-input UI must disable symbol buttons");
    Check(IsWindowVisible(palette) && !TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol) && f.document->text.empty(),
        "Non-input UI dismissed the palette or accepted stale insertion");
    ShowWindow(f.context->view->owner,SW_MINIMIZE);
    Check(IsWindowVisible(palette),"Minimizing the editor hid its independent palette");
    ShowWindow(f.context->view->owner,SW_RESTORE);
    FocusSymbolWindow(f.context->view->owner);
    manager->context(f.context.Get()); f.service->OnSetFocus(TRUE);
    f.service->OnSetThreadFocus();
    f.service->OnSetFocus(static_cast<ITfDocumentMgr*>(manager),nullptr);
    refresh(); Check(buttonsEnabled(),"Returning to the editor must re-enable symbol buttons");
    Check(IsWindowVisible(palette) && GetActiveWindow()==active && GetFocus()==focus,"Returning to editor dismissed palette or stole focus");
    f.context->readOnly=true;
    refresh(); Check(!buttonsEnabled(),"Read-only context must disable symbol buttons");
    Check(!TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol),"Read-only context accepted a routed symbol");
    f.context->readOnly=false;
    refresh(); Check(buttonsEnabled(),"Writable context must restore symbol buttons");
    // Malformed and non-inventory payloads cannot become arbitrary text edits.
    const auto payload=[&](ULONG_PTR tag,DWORD bytes,const void* text) {
        COPYDATASTRUCT data{tag,bytes,const_cast<void*>(text)};
        return SendMessageW(TextServiceTestAccess::symbolDispatch(*f.service.Get()),WM_COPYDATA,0,reinterpret_cast<LPARAM>(&data));
    };
    const wchar_t unknown[]=L"arbitrary command";
    Check(!payload(0x4B535931,sizeof(unknown),unknown) && !payload(0,4,L"a") &&
        !payload(0x4B535931,3,L"a") && !payload(0x4B535931,8192,L"a") &&
        !payload(0x4B535931,4,L"ab"),"Malformed symbol payload was accepted");
    // Queue against a new field, then lose focus before the asynchronous edit.
    const auto oldDocument=f.document;
    auto newDocument=std::make_shared<Document>(); ComPtr<Context> newContext;
    newContext.Attach(new Context(newDocument)); manager->context(newContext.Get());
    f.service->OnSetFocus(static_cast<ITfDocumentMgr*>(manager),nullptr);
    Check(TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol) && newContext->pending,
        "Symbol must resolve the current field and queue an asynchronous edit");
    f.service->OnKillThreadFocus(); manager->threadFocused=false;
    newContext->drainAll();
    Check(newDocument->text.empty() && oldDocument->text.empty() && IsWindowVisible(palette),
        "Stale routed symbol edited a field or dismissed the palette");
    manager->threadFocused=true; f.service->OnSetThreadFocus();
    {
        Fixture inactive(L"",false,false); Fresh(inactive);
        inactive.service->OnSetThreadFocus(); inactive.service->OnSetFocus(FALSE);
        Check(TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol),"Route symbol past an inactive service to replacement field");
        Check(!inactive.context->pending && inactive.document->text.empty(),"Inactive service accepted the symbol");
    }
    newContext->drainAll();
    Check(newDocument->text==symbol && oldDocument->text.empty(),"Routed symbol went to the old field");
    const auto& secondSymbol=BuiltinSymbolCategories().front().items[1].text;
    Check(TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol) &&
        TextServiceTestAccess::routeSymbol(*f.service.Get(),secondSymbol) &&
        TextServiceTestAccess::routeSymbol(*f.service.Get(),symbol),"Queue consecutive symbol selections");
    newContext->drainAll();
    Check(newDocument->text==symbol+symbol+secondSymbol+symbol && newDocument->insertions.size()==4 &&
        IsWindowVisible(palette),"Rapid selections invalidated each other or closed the palette");
    manager->context(f.context.Get());
    show();
    // A real child process becomes foreground; selecting the old process's
    // palette must reach the child, without touching the original field.
    const std::string readyName="Local\\KeyKeySymbolRouting-"+std::to_string(GetCurrentProcessId());
    const HANDLE ready=CreateEventA(nullptr,TRUE,FALSE,readyName.c_str());
    Check(ready!=nullptr,"Create cross-process symbol ready event");
    wchar_t executable[32768]{}; GetModuleFileNameW(nullptr,executable,static_cast<DWORD>(std::size(executable)));
    wchar_t peer[32768]{};
    if (GetEnvironmentVariableW(L"KEYKEY_SYMBOL_TEST_PEER",peer,static_cast<DWORD>(std::size(peer))))
        wcscpy_s(executable,peer);
    const std::wstring command=L"\""+std::wstring(executable)+L"\" --symbol-receiver "+
        std::wstring(readyName.begin(),readyName.end());
    std::vector<wchar_t> mutableCommand(command.begin(),command.end()); mutableCommand.push_back(0);
    STARTUPINFOW startup{sizeof(startup)}; PROCESS_INFORMATION child{};
    f.service->OnKillThreadFocus(); manager->threadFocused=false;
    Check(CreateProcessW(executable,mutableCommand.data(),nullptr,nullptr,FALSE,0,nullptr,nullptr,&startup,&child)!=FALSE,
        "Start cross-process symbol receiver");
    CloseHandle(child.hThread);
    struct ChildCleanup { HANDLE process,ready; ~ChildCleanup() {
        if (WaitForSingleObject(process,0)==WAIT_TIMEOUT) { TerminateProcess(process,2); WaitForSingleObject(process,2000); }
        CloseHandle(process); CloseHandle(ready);
    } } cleanup{child.hProcess,ready};
    const auto readyUntil=GetTickCount64()+8000;
    // The receiver explicitly asks the existing palette's UI thread to
    // restore itself. Keep that thread responsive during child startup.
    while (WaitForSingleObject(ready,0)!=WAIT_OBJECT_0 && GetTickCount64()<readyUntil) {
        PumpSymbolMessages(); Sleep(1);
    }
    Check(WaitForSingleObject(ready,0)==WAIT_OBJECT_0,"Cross-process receiver did not become ready");
    const HWND sharedPalette=SymbolPanel::visibleWindow();
    DWORD paletteProcess=0; GetWindowThreadProcessId(sharedPalette,&paletteProcess);
    Check(sharedPalette && paletteProcess==GetCurrentProcessId() && IsWindowVisible(sharedPalette),
        "App switch dismissed or duplicated the original palette");
    refresh(); Check(buttonsEnabled(),"Foreground receiver must enable symbols across processes");
    for (const int id : {100,101,100}) {
        const HWND item=GetDlgItem(GetDlgItem(GetDlgItem(sharedPalette,10),11),id);
        Check(item!=nullptr,"Cross-process selection item missing");
        SendMessageW(item,WM_LBUTTONDOWN,MK_LBUTTON,MAKELPARAM(5,5));
        SendMessageW(item,WM_LBUTTONUP,0,MAKELPARAM(5,5));
        Check(IsWindowVisible(sharedPalette),"Selection dismissed the shared palette");
    }
    Check(WaitForSingleObject(child.hProcess,8000)==WAIT_OBJECT_0,"Cross-process symbol receiver timed out");
    DWORD exitCode=1; GetExitCodeProcess(child.hProcess,&exitCode);
    Check(exitCode==0 && oldDocument->text.empty(),"Cross-process symbol routing failed or edited the original App");
    refresh(); Check(!buttonsEnabled() && IsWindowVisible(palette),"Receiver exit must disable symbols and retain the palette");
    const HWND dispatch=TextServiceTestAccess::symbolDispatch(*f.service.Get());
    Success(f.service->Deactivate(),"Deactivate symbol dispatch");
    Check(!IsWindow(dispatch) && !TextServiceTestAccess::symbolDispatch(*f.service.Get()),
        "Deactivated service retained its native symbol dispatch");
    std::cout<<"Symbol palette: non-input UI, minimize, focus, malformed payload, replacement field, stale edits and cross-process selection passed\n";
}

void TestGuanyinmaHostEffects() {
    const auto profile=std::filesystem::temp_directory_path()/("KeyKey-Rust-TSF-"+std::to_string(GetCurrentProcessId()));
    std::filesystem::create_directories(profile);
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
    const auto core=[](const char* name) {
        std::ofstream file(LoaderPreferencesPath(),std::ios::binary);
        file << "<plist><dict><key>InputCore</key><string>" << name << "</string></dict></plist>";
    };
    core("Guanyinma");
    { Fixture f(L"",false,false); Fresh(f);
      Check(TextServiceTestAccess::guanyinma(*f.service.Get()),"TSF did not select Rust");
      Type(f,L"su3cl3"); Check(f.document->text==L"你好","Rust preedit not written by TSF");
      f.document->failSelection=true;
      Check(TextServiceTestAccess::key(*f.service.Get(),f.context.Get(),Special(VK_RETURN)),"Commit key must stay consumed");
      Check(TextServiceTestAccess::retained(*f.service.Get()) && f.document->text==L"你好","Rejected caret must retain Rust effects");
      core("Manjusri");
      Check(TextServiceTestAccess::guanyinma(*f.service.Get()),"Preference changed core before host acknowledgement");
      f.document->failSelection=false; Type(f,L"s");
      Check(TextServiceTestAccess::guanyinma(*f.service.Get()) && f.document->text==L"你好ㄋ" &&
            !TextServiceTestAccess::retained(*f.service.Get()),"Retry duplicated Rust commit or lost single-core input"); }
    Check(ShutdownEngineRuntime(),"Rust TSF runtime cleanup");
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",nullptr);
    std::filesystem::remove_all(profile);
    std::cout << "Rust TSF preedit, retained host effects and obsolete preference isolation passed\n";
}
int main(int argc,char** argv) {
    try {
        g_module = GetModuleHandleW(nullptr);
        if (argc==2 && std::string(argv[1])=="--guanyinma") { TestGuanyinmaHostEffects(); return 0; }
        if (argc==2 && std::string(argv[1])=="--symbol-worker-thread") {
            const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/
                ("symbol-worker-"+std::to_string(GetCurrentProcessId()));
            std::filesystem::create_directories(profile);
            SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
            TestSymbolWorkerThread(); return 0;
        }
        if (argc==2 && std::string(argv[1])=="--symbol-reopen") {
            const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/
                ("symbol-reopen-"+std::to_string(GetCurrentProcessId()));
            std::filesystem::create_directories(profile);
            SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
            TestSymbolReopen(); return 0;
        }
        if (argc==2 && std::string(argv[1])=="--shift-toggle") {
            const auto profile=std::filesystem::temp_directory_path()/("keykey-shift-"+std::to_string(GetCurrentProcessId()));
            std::filesystem::create_directories(profile);
            SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
            try { TestShiftToggle(); } catch (...) { std::filesystem::remove_all(profile); throw; }
            std::filesystem::remove_all(profile); return 0;
        }
        if (argc==2 && std::string(argv[1])=="--caps-lock") {
            const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/
                ("caps-lock-"+std::to_string(GetCurrentProcessId()));
            std::filesystem::create_directories(profile);
            SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
            TestCapsLock(); return 0;
        }
        if (argc==3 && std::string(argv[1])=="--symbol-receiver") return SymbolReceiver(argv[2]);
        if (argc==2 && std::string(argv[1])=="--symbol-routing") {
            const auto profile=std::filesystem::current_path()/"LayoutTestProfiles"/
                ("symbols-"+std::to_string(GetCurrentProcessId()));
            std::filesystem::create_directories(profile);
            SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",profile.c_str());
            TestSymbolPaletteRouting(); return 0;
        }
        TestCandidateLayout();
        TestCandidateEscape();
        TestHostContracts();
        TestSymbolShortcut();
        TestModeFailureAndCancellation();
        TestPersistentModeRecovery();
        TestOrderedInput();
        const std::wstring traditional=L"\x81FA\x7063", simplified=L"\x53F0\x6E7E";
        { Fixture f(traditional);
          Success(TextServiceTestAccess::commit(*f.service.Get(),f.context.Get(),traditional),"Commit");
          Check(f.document->text == simplified && f.document->writes.size()==1 && f.composition->ends==1,
                "Standard commit converts once and ends once"); }
        { Fixture f(traditional,false,true);
          Success(f.service->commitCompositionForModeSwitch(1,f.context.Get()),"Mode switch old snapshot");
          Check(f.document->text==traditional,"Changing state preserves old traditional snapshot");
          Success(TextServiceTestAccess::commit(*f.service.Get(),f.context.Get(),traditional),"Next commit");
          Check(f.document->text==traditional+simplified,"New state applies to subsequent commit"); }
        { Fixture f(traditional,true,false);
          Success(f.service->OnSetFocus(FALSE),"Focus loss");
          Check(f.document->text==simplified && f.composition->ends==1,"Focus loss converts captured old state"); }
        { Fixture f(traditional,true,false);
          f.context->queue=true; f.context->rejectSync=true;
          Check(TextServiceTestAccess::request(*f.service.Get()) && f.context->pending,"Locked sync request schedules async preserving commit");
          Check(f.document->text==traditional && f.composition->ends==0,"Queued mode switch does not prematurely replace text");
          Success(f.context->drain(),"Deferred mode switch");
          Check(f.document->text==simplified && f.composition->ends==1,"Deferred mode switch uses captured old output state"); }
        { Fixture f(traditional);
          EngineResult result; result.committedText=traditional; result.compositionText=traditional;
          result.compositionCursor=static_cast<LONG>(traditional.size());
          Success(TextServiceTestAccess::update(*f.service.Get(),f.context.Get(),result),"Long push");
          Check(f.document->text==simplified+traditional,"Long push converts committed prefix and keeps preedit traditional");
          Check(f.document->writes.size()==2,"Prefix and preedit each written once"); }
        { Fixture f(traditional);
          Success(f.service->commitCompositionForModeSwitch(1,f.context.Get()),"Finish before symbol");
          const std::wstring symbol=L"v(\xFFE3\xFE36\xFFE3)y \x81FA\x7063 ABC";
          Success(TextServiceTestAccess::commit(*f.service.Get(),f.context.Get(),symbol),"Symbol commit policy");
          Check(f.document->text==simplified+L"v(\xFFE3\xFE36\xFFE3)y \x53F0\x6E7E ABC",
                "Explicit symbols preserve ASCII/fullwidth forms and convert Han once"); }
        { Fixture f(traditional);
          f.document->failWrite=true;
          Check(FAILED(f.service->commitCompositionForModeSwitch(1,f.context.Get())),"Conversion write failure propagates");
          Check(f.composition->ends==0 && TextServiceTestAccess::composition(*f.service.Get())==f.composition.Get(),
                "Failed write preserves composition"); }
        { Fixture f(traditional);
          Success(f.service->OnCompositionTerminated(1,f.composition.Get()),"Host termination");
          Check(f.document->text==simplified && f.document->writes.size()==1,"Host termination converts once");
          Success(f.service->OnCompositionTerminated(1,f.composition.Get()),"Duplicate termination");
          Check(f.document->writes.size()==1,"Repeated host termination does not reconvert"); }
        { Fixture f(traditional);
          f.context->queue=true;
          TextServiceTestAccess::abandon(*f.service.Get());
          Check(f.context->pending && !TextServiceTestAccess::composition(*f.service.Get()),"Abandon queues preserving edit");
          ComPtr<Range> nextRange; nextRange.Attach(new Range(f.document,0,2));
          ComPtr<Composition> next; next.Attach(new Composition(nextRange.Get(),f.service.Get()));
          TextServiceTestAccess::state(*f.service.Get(),f.context.Get(),next.Get(),false,false);
          Success(f.context->drain(),"Queued abandon");
          Check(f.document->text==simplified && f.composition->ends==1,"Abandon preserves and converts old text");
          Check(TextServiceTestAccess::composition(*f.service.Get())==next.Get(),"Stale termination does not reset new composition");
          auto writes=f.document->writes.size();
          Success(f.service->commitCompositionForModeSwitch(1,f.context.Get(),f.composition.Get()),"Stale mode callback");
          Check(f.document->writes.size()==writes && next->ends==0,"Expected-composition mismatch ignores stale callback"); }
        for (int failedRead : {0,1}) {
          const std::wstring longText(2200,L'\x81FA');
          Fixture f(longText); f.document->failReadAfter=failedRead;
          Check(FAILED(f.service->commitCompositionForModeSwitch(1,f.context.Get())),"Failed range read propagates");
          Check(f.document->text==longText && f.document->writes.empty() && f.composition->ends==0,
                "Failed first/partial read does not truncate or terminate composition");
        }
        for (int failedRead : {0,1}) {
          const std::wstring longText(2200,L'\x81FA');
          Fixture f(longText); f.document->failReadAfter=failedRead; f.context->queue=true;
          TextServiceTestAccess::abandon(*f.service.Get());
          Check(FAILED(f.context->drain()),"Abandon range read failure propagates");
          Check(f.document->text==longText && f.document->writes.empty() && f.composition->ends==0,
                "Abandon failed first/partial read keeps original complete text");
        }
        for (int failedRead : {0,1}) {
          const std::wstring longText(2200,L'\x81FA');
          Fixture f(longText); f.document->failReadAfter=failedRead;
          Success(f.service->OnCompositionTerminated(1,f.composition.Get()),"Host termination with failed read");
          Check(f.document->text==longText && f.document->writes.empty(),"Host termination failed read never writes partial text");
        }
        { Fixture f(traditional); f.document->failWrite=true; f.context->queue=true;
          TextServiceTestAccess::abandon(*f.service.Get());
          Check(FAILED(f.context->drain()),"Abandon SetText failure propagates");
          Check(f.document->text==traditional && f.composition->ends==0,"Abandon failed write keeps text and does not end"); }
        { Fixture f(std::wstring(66000,L'\x81FA'));
          const auto original=f.document->text;
          Check(FAILED(f.service->commitCompositionForModeSwitch(1,f.context.Get())),"Oversized range rejected");
          Check(f.document->text==original && f.document->writes.empty() && f.composition->ends==0,
                "Read size bound cannot commit truncated text"); }
        for (int badRead : {0,1}) for (ULONG count : {1025UL, 0xffffffffUL}) {
          for (int route : {0,1,2}) {
            const std::wstring original(2200,L'\x81FA');
            Fixture f(original); f.document->malformedReadAt=badRead; f.document->malformedCount=count;
            if (route==0) {
              Check(FAILED(f.service->commitCompositionForModeSwitch(1,f.context.Get())),"Invalid host count rejected");
              Check(TextServiceTestAccess::composition(*f.service.Get())==f.composition.Get(),"Invalid count preserves composition");
            } else if (route==1) {
              f.context->queue=true; TextServiceTestAccess::abandon(*f.service.Get());
              Check(FAILED(f.context->drain()),"Deferred invalid host count rejected");
            } else {
              Success(f.service->OnCompositionTerminated(1,f.composition.Get()),"Host termination with invalid count");
            }
            Check(f.document->text==original && f.document->writes.empty() && f.composition->ends==0,
                  "Malformed first/partial read never writes or ends composition");
          }
        }
        for (size_t length : {size_t(1024),size_t(65536),size_t(65537)}) {
          const std::wstring original(length,L'a'); Fixture f(original,false,false);
          const auto result=f.service->commitCompositionForModeSwitch(1,f.context.Get());
          Check(length<=65536 ? SUCCEEDED(result) : FAILED(result),"Exact range length boundary");
          Check(f.document->text==original,"Range boundary preserves all characters");
          Check(f.composition->ends==(length<=65536 ? 1 : 0),"Only valid lengths end composition");
        }
        Check(g_objectCount==0,"TextService object cleanup");
        Check(ShutdownEngineRuntime(),"Idle engine cleanup");
        Check(ShutdownEngineRuntime(),"Repeated idle cleanup");
        for (int cycle=0;cycle<3;++cycle) {
          auto session=KeyKeyEngineSession::CreateControlled("SmartMandarin");
          Check(session && session->ready(),"Recreate runtime after cleanup");
          Check(!ShutdownEngineRuntime(),"Live session prevents runtime cleanup");
          session.reset();
          BeginOrderedEngineInput();
          Check(!ShutdownEngineRuntime(),"Ordered input prevents runtime cleanup");
          EndOrderedEngineInput();
          Check(ShutdownEngineRuntime(),"Release recreated runtime");
        }
        SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR",nullptr);
        std::cout << "TSF candidate layout recovery, output snapshots, commit/preedit, focus, symbols, and stale callbacks passed\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        if (std::string(error.what())=="Symbol test requires an interactive foreground desktop") return 77;
        return 1;
    }
}
