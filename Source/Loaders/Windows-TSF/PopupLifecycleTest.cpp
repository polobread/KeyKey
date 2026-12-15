#include "CandidateWindow.h"
#include "ModuleState.h"
#include "SymbolPanel.h"

#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>

namespace KeyKey::WindowsTsf {
HMODULE g_module = nullptr;
std::atomic<long> g_objectCount{0};
std::atomic<long> g_serverLocks{0};
struct PopupLifecycleTestAccess {
    static std::array<COLORREF,4> palette(CandidateTheme theme, bool dark, bool contrast, const std::wstring& color) {
        const auto p = CandidateWindow::paletteFor(theme, dark, contrast, color);
        return {p.background, p.foreground, p.highlight, p.highlightText};
    }
    static std::array<COLORREF,4> colors(const CandidateWindow& popup) {
        const auto& p = popup.palette_;
        return {p.background, p.foreground, p.highlight, p.highlightText};
    }
    static SIZE prepare(CandidateWindow& popup, UINT dpi, bool horizontal, CandidateTheme theme, const std::wstring& color) {
        popup.candidates_ = {{L"1",L"理完"},{L"2",L"完"},{L"3",L"玩"},{L"4",L"丸"},
                             {L"5",L"頑"},{L"6",L"烷"},{L"7",L"芄"},{L"8",L"紈"}};
        popup.highlightedIndex_ = 2;
        popup.horizontal_ = horizontal;
        popup.updateFont(dpi);
        popup.palette_ = CandidateWindow::paletteFor(theme, false, false, color);
        const auto size = popup.measureContent();
        const auto windowSize = popup.windowSizeForContent(size);
        SetWindowPos(popup.window_,nullptr,0,0,windowSize.cx,windowSize.cy,SWP_NOACTIVATE|SWP_NOZORDER);
        return size;
    }
    static void draw(CandidateWindow& popup, HDC dc) { popup.draw(dc); }
    static POINT selectedPixel(const CandidateWindow& popup) {
        return popup.horizontal_ ? POINT{popup.cellWidths_[0]+popup.cellWidths_[1]+MulDiv(4,popup.dpi_,96)+1,1}
            : POINT{1,2*(popup.rowHeight_+MulDiv(2,popup.dpi_,96))+1};
    }
    static HWND window(const CandidateWindow& popup) { return popup.window_; }
    static void create(CandidateWindow& popup, HWND owner) { popup.ensureWindow(owner); }
    static HFONT font(const CandidateWindow& popup) { return popup.font_; }
    static bool empty(const CandidateWindow& popup) {
        return popup.candidates_.empty() && popup.cellWidths_.empty();
    }
};
struct SymbolPanelTestAccess {
    static HWND window(const SymbolPanel& popup) { return popup.window_; }
    static HWND item(const SymbolPanel& popup) { return GetDlgItem(popup.content_,100); }
    static void rememberPosition(SymbolPanel& popup) {
        RECT bounds{}; GetWindowRect(popup.window_, &bounds);
        popup.position_ = {bounds.left, bounds.top}; popup.hasPosition_ = true;
    }
    static std::vector<HFONT> fonts(const SymbolPanel& popup) {
        return {popup.font_, popup.symbolFont_, popup.emojiFont_};
    }
    static UINT dpi(const SymbolPanel& popup) { return popup.dpi_; }
};
}  // namespace KeyKey::WindowsTsf

namespace {
using namespace KeyKey::WindowsTsf;
constexpr RECT kAnchor{40, 40, 80, 70};
const std::vector<EngineCandidate> kCandidates{{L"1", L"candidate"}, {L"2", L"second"}};

void Check(bool condition, const char* message) {
    if (!condition) throw std::runtime_error(message);
}

double Luminance(COLORREF color) {
    const auto linear=[](BYTE value) { const double c=value/255.0; return c<=0.04045 ? c/12.92 : std::pow((c+0.055)/1.055,2.4); };
    return 0.2126*linear(GetRValue(color))+0.7152*linear(GetGValue(color))+0.0722*linear(GetBValue(color));
}
double Contrast(COLORREF a, COLORREF b) {
    const double x=Luminance(a), y=Luminance(b);
    return (std::max(x,y)+0.05)/(std::min(x,y)+0.05);
}

struct Bitmap {
    HDC dc = CreateCompatibleDC(nullptr);
    HBITMAP bitmap = nullptr;
    HGDIOBJ previous = nullptr;
    void* pixels = nullptr;
    BITMAPINFO info{};
    Bitmap(SIZE size) {
        info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER); info.bmiHeader.biWidth=size.cx;
        info.bmiHeader.biHeight=-size.cy; info.bmiHeader.biPlanes=1; info.bmiHeader.biBitCount=32;
        bitmap=CreateDIBSection(dc,&info,DIB_RGB_COLORS,&pixels,nullptr,0);
        Check(dc && bitmap && pixels,"Cannot create candidate rendering bitmap");
        previous=SelectObject(dc,bitmap);
    }
    ~Bitmap() { SelectObject(dc,previous); DeleteObject(bitmap); DeleteDC(dc); }
    void save(const std::filesystem::path& path) {
        GdiFlush();
        BITMAPFILEHEADER header{}; header.bfType=0x4d42; header.bfOffBits=sizeof(header)+sizeof(BITMAPINFOHEADER);
        const DWORD bytes=info.bmiHeader.biWidth*(-info.bmiHeader.biHeight)*4;
        header.bfSize=header.bfOffBits+bytes;
        std::ofstream out(path,std::ios::binary);
        out.write(reinterpret_cast<const char*>(&header),sizeof(header));
        out.write(reinterpret_cast<const char*>(&info.bmiHeader),sizeof(BITMAPINFOHEADER));
        out.write(static_cast<const char*>(pixels),bytes);
        Check(out.good(),"Cannot save candidate rendering preview");
    }
};

void CandidateThemes() {
    HWND owner=CreateWindowExW(0,L"STATIC",L"Isolated candidate theme owner",WS_OVERLAPPEDWINDOW,
        0,0,500,250,nullptr,nullptr,g_module,nullptr);
    Check(owner!=nullptr,"Cannot create candidate theme owner");
    {
        CandidateWindow popup;
        PopupLifecycleTestAccess::create(popup,owner);
        Check(PopupLifecycleTestAccess::window(popup)!=nullptr,"Cannot create candidate theme window");
        for (const auto* color : {L"Default",L"Green",L"Yellow",L"Red"}) {
            const auto light=PopupLifecycleTestAccess::palette(CandidateTheme::Light,true,false,color);
            const auto dark=PopupLifecycleTestAccess::palette(CandidateTheme::Dark,false,false,color);
            Check(light==PopupLifecycleTestAccess::palette(CandidateTheme::System,false,false,color) &&
                dark==PopupLifecycleTestAccess::palette(CandidateTheme::System,true,false,color),"System theme did not select matching palette");
            Check(Luminance(light[0])>Luminance(dark[0]) && Luminance(light[1])<Luminance(dark[1]) &&
                Luminance(dark[2])>Luminance(light[2]),"Light/dark color families did not adapt");
            for (const auto& palette : {light,dark}) {
                Check(Contrast(palette[0],palette[1])>=4.5 && Contrast(palette[2],palette[3])>=4.5,
                    "Candidate text contrast below 4.5:1");
            }
            for (auto theme : {CandidateTheme::System,CandidateTheme::Light,CandidateTheme::Dark}) {
                const auto hc=PopupLifecycleTestAccess::palette(theme,true,true,color);
                Check(hc==std::array<COLORREF,4>{GetSysColor(COLOR_WINDOW),GetSysColor(COLOR_WINDOWTEXT),
                    GetSysColor(COLOR_HIGHLIGHT),GetSysColor(COLOR_HIGHLIGHTTEXT)},"High contrast did not override candidate colors");
            }
        }
        wchar_t preview[MAX_PATH]{};
        GetEnvironmentVariableW(L"KEYKEY_TEST_CANDIDATE_PREVIEW_DIR",preview,MAX_PATH);
        if (*preview) std::filesystem::create_directories(preview);
        for (UINT dpi : {96u,144u,192u}) for (bool horizontal : {false,true}) {
            SIZE previous{};
            for (auto theme : {CandidateTheme::Light,CandidateTheme::Dark}) for (const auto* color : {L"Default",L"Green",L"Yellow",L"Red"}) {
                const auto size=PopupLifecycleTestAccess::prepare(popup,dpi,horizontal,theme,color);
                Check(!previous.cx || (size.cx==previous.cx && size.cy==previous.cy),"Palette changed candidate geometry");
                previous=size;
                Bitmap rendered(size);
                PopupLifecycleTestAccess::draw(popup,rendered.dc);
                const auto palette=PopupLifecycleTestAccess::colors(popup);
                const auto selected=PopupLifecycleTestAccess::selectedPixel(popup);
                Check(GetPixel(rendered.dc,0,0)==palette[0] && GetPixel(rendered.dc,selected.x,selected.y)==palette[2],
                    "Native candidate paint ignored background or selected color");
                if (*preview && dpi==192 && !horizontal) rendered.save(std::filesystem::path(preview)/
                    ((theme==CandidateTheme::Dark ? std::wstring(L"dark-") : std::wstring(L"light-"))+color+L".bmp"));
            }
        }
        const HWND window=PopupLifecycleTestAccess::window(popup);
        RECT before{}; GetWindowRect(window,&before);
        for (const auto* theme : {"light","dark"}) {
            { std::ofstream out(LoaderPreferencesPath()); out<<"<plist><dict><key>CandidateWindowTheme</key><string>"
                <<theme<<"</string><key>HighlightColor</key><string>Green</string></dict></plist>"; }
            for (UINT message : {WM_SETTINGCHANGE,WM_THEMECHANGED,WM_SYSCOLORCHANGE}) {
                SendMessageW(window,message,0,0);
                const auto expected=PopupLifecycleTestAccess::palette(std::string(theme)=="dark" ? CandidateTheme::Dark : CandidateTheme::Light,
                    false,false,L"Green");
                HIGHCONTRASTW hc{sizeof(hc)}; SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof(hc),&hc,0);
                if (!(hc.dwFlags&HCF_HIGHCONTRASTON)) Check(PopupLifecycleTestAccess::colors(popup)==expected,"Theme event did not refresh open candidate palette");
            }
        }
        RECT after{}; GetWindowRect(window,&after);
        Check(EqualRect(&before,&after) && !IsWindowVisible(window),"Theme event moved or showed hidden candidate window");
    }
    DestroyWindow(owner);
    std::cout<<"Candidate palettes, contrast, theme events and native rendering at 100/150/200% passed\n";
}

std::vector<std::pair<DWORD,HWND>> imeEvents;
void CALLBACK RecordImeEvent(HWINEVENTHOOK,DWORD event,HWND window,LONG,LONG,DWORD,DWORD) {
    imeEvents.emplace_back(event,window);
}
void PumpMessages() {
    MSG message{};
    while (PeekMessageW(&message,nullptr,0,0,PM_REMOVE)) { TranslateMessage(&message); DispatchMessageW(&message); }
}
int EventCount(DWORD event,HWND window) {
    PumpMessages();
    return static_cast<int>(std::count(imeEvents.begin(),imeEvents.end(),std::make_pair(event,window)));
}

struct Host {
    HWND window = CreateWindowExW(0, L"STATIC", L"KeyKey popup lifecycle test",
        WS_OVERLAPPEDWINDOW, 20, 20, 500, 250, nullptr, nullptr, g_module, nullptr);
    HWND edit = nullptr;
    Host() {
        Check(window != nullptr, "Cannot create native owner");
        edit = CreateWindowExW(0, L"EDIT", L"", WS_CHILD | WS_VISIBLE,
            10, 10, 200, 40, window, nullptr, g_module, nullptr);
        Check(edit != nullptr, "Cannot create native edit");
        ShowWindow(window, SW_SHOWNOACTIVATE);
        SetActiveWindow(window);
        SetFocus(edit);
    }
    ~Host() { if (window) DestroyWindow(window); }
    void destroy() { DestroyWindow(window); window = edit = nullptr; }
};

void CheckNoActivation(HWND active, HWND focused, HWND popup) {
    Check(GetActiveWindow() == active && GetFocus() == focused,
        "Popup stole owner activation or edit focus");
    Check(SendMessageW(popup, WM_MOUSEACTIVATE, 0, 0) == MA_NOACTIVATE,
        "Popup click must not activate its window");
}

void CandidateLifecycle() {
    CandidateWindow popup;
    popup.hide();
    popup.hide();
    Check(!PopupLifecycleTestAccess::window(popup), "Initial hide created a popup");
    Host host;
    PopupLifecycleTestAccess::create(popup, host.window);
    HWND window = PopupLifecycleTestAccess::window(popup);
    Check(window && !IsWindowVisible(window), "New popup must be initially hidden");
    popup.hide();
    Check(!IsWindow(window) && !PopupLifecycleTestAccess::window(popup),
        "Unused candidate HWND was not retired");
    Check(ShowOwnedPopups(host.window, TRUE) != FALSE, "Owner restore failed");
    Check(!IsWindowVisible(window), "Initially hidden popup appeared on owner restore");

    popup.show(host.window, kAnchor, kCandidates, 0);
    window = PopupLifecycleTestAccess::window(popup);
    const HFONT font = PopupLifecycleTestAccess::font(popup);
    Check(font && GetObjectType(font) == OBJ_FONT, "Candidate font missing");
    popup.hide();
    Check(!PopupLifecycleTestAccess::window(popup) && !IsWindow(window) &&
          PopupLifecycleTestAccess::empty(popup), "Normal cancel retained an empty candidate HWND");
    Check(PopupLifecycleTestAccess::font(popup) == font && GetObjectType(font) == OBJ_FONT,
        "Normal cancel discarded the reusable candidate font");
    Check(!SetWindowPos(window, HWND_TOPMOST, 0, 0, 0, 0,
                       SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW),
        "A canceled candidate HWND can still be shown topmost");
    popup.show(host.window, kAnchor, kCandidates, 0);
    window = PopupLifecycleTestAccess::window(popup);
    Check(ShowOwnedPopups(host.window, FALSE) != FALSE &&
          ShowOwnedPopups(host.window, TRUE) != FALSE && IsWindowVisible(window) &&
          !PopupLifecycleTestAccess::empty(popup),
        "Temporary owner hide must restore live candidate content");

    // A host restoration message already queued before cancellation cannot
    // act on the empty old popup. No new HWND is created until a new result.
    Check(PostMessageW(window, WM_SHOWWINDOW, TRUE, SW_PARENTOPENING) != FALSE,
        "Cannot queue owner restore for candidate");
    popup.hide();
    MSG message{};
    while (PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) DispatchMessageW(&message);
    Check(!IsWindow(window) && !PopupLifecycleTestAccess::window(popup),
        "Queued owner restore retained a canceled candidate");

    for (int cycle = 0; cycle < 5; ++cycle) {
        const HWND active = GetActiveWindow(), focused = GetFocus();
        popup.show(host.window, kAnchor, kCandidates, 0);
        window = PopupLifecycleTestAccess::window(popup);
        Check(IsWindowVisible(window), "Candidate did not show");
        Check(GetWindow(window, GW_OWNER) == host.window, "Candidate has wrong owner");
        CheckNoActivation(active, focused, window);
        Check(ShowOwnedPopups(host.window, FALSE) != FALSE, "Owner popup hide failed");
        Check(!IsWindowVisible(window), "Owner did not temporarily hide candidate");
        popup.hide();
        popup.hide();
        Check(!IsWindow(window), "Suppressed candidate HWND was not retired");
        Check(PopupLifecycleTestAccess::empty(popup), "Hide retained candidate content");
        Check(ShowOwnedPopups(host.window, TRUE) != FALSE, "Owner popup restore failed");
        Check(!PopupLifecycleTestAccess::window(popup) ||
              !IsWindowVisible(PopupLifecycleTestAccess::window(popup)),
            "Owner restore reopened an empty candidate popup");
    }
    popup.show(host.window, kAnchor, kCandidates, 1);
    host.destroy();
    Check(!PopupLifecycleTestAccess::window(popup), "Destroyed owner retained candidate HWND");
    popup.hide();
    Host replacement;
    popup.show(replacement.window, kAnchor, kCandidates, 0);
    window = PopupLifecycleTestAccess::window(popup);
    Check(window && IsWindowVisible(window) && GetWindow(window, GW_OWNER) == replacement.window,
        "Candidate did not recreate for replacement owner");
    CheckNoActivation(replacement.window, replacement.edit, window);
    Check(ShowOwnedPopups(replacement.window, FALSE) != FALSE, "Replacement owner hide failed");
    popup.show(replacement.window, kAnchor, {}, 0);
    Check(ShowOwnedPopups(replacement.window, TRUE) != FALSE, "Replacement owner restore failed");
    Check(!PopupLifecycleTestAccess::window(popup) ||
          !IsWindowVisible(PopupLifecycleTestAccess::window(popup)),
        "Empty candidate update returned on owner restore");
    popup.hide();

    // A busy host can delay painting after the first candidate is shown.
    // Cancel without pumping WM_PAINT: the pending blank surface must retire,
    // and the next result must still have a valid region that can be painted.
    popup.show(replacement.window, kAnchor, kCandidates, 0);
    window = PopupLifecycleTestAccess::window(popup);
    Check(GetUpdateRect(window, nullptr, FALSE) != FALSE,
        "First candidate paint was not pending for delayed-paint check");
    popup.hide();
    Check(!IsWindow(window) && !PopupLifecycleTestAccess::window(popup),
        "Cancel before painting retained a candidate HWND");
    popup.show(replacement.window, kAnchor, kCandidates, 1);
    window = PopupLifecycleTestAccess::window(popup);
    Check(UpdateWindow(window) != FALSE &&
          !GetUpdateRect(window, nullptr, FALSE) && IsWindowVisible(window),
        "Candidate did not paint after a delayed-paint cancellation");
    CheckNoActivation(replacement.window, replacement.edit, window);
    popup.hide();
}

void SymbolLifecycle() {
    SymbolPanel popup;
    popup.hide();
    Host host;
    int selections = 0;
    const auto select = [&](const std::wstring&) { ++selections; };
    const HWND active = GetActiveWindow(), focused = GetFocus();
    Check(popup.show(host.window, kAnchor, select), "Symbol panel did not show");
    HWND window = SymbolPanelTestAccess::window(popup);
    HWND firstItem = SymbolPanelTestAccess::item(popup);
    Check(firstItem && IsWindowEnabled(firstItem), "Symbol item missing for stale command check");
    CheckNoActivation(active, focused, window);
    popup.hide();
    Check(!SymbolPanelTestAccess::window(popup) && !IsWindow(window),
        "Normal symbol cancellation retained its native surface");
    Check(!SetWindowPos(window,HWND_TOPMOST,0,0,0,0,
        SWP_NOACTIVATE|SWP_NOMOVE|SWP_NOSIZE|SWP_SHOWWINDOW),
        "Canceled symbol HWND can still be shown topmost");
    SendMessageW(window, WM_COMMAND, MAKEWPARAM(100, BN_CLICKED),
        reinterpret_cast<LPARAM>(firstItem));
    Check(selections == 0, "Normally hidden symbol panel dispatched stale selection");
    Check(popup.show(host.window, kAnchor, select), "Symbol panel did not reopen for suppression");
    window = SymbolPanelTestAccess::window(popup);
    firstItem = SymbolPanelTestAccess::item(popup);
    Check(firstItem && IsWindowEnabled(firstItem), "Reopened symbol item missing");
    Check(ShowOwnedPopups(host.window, FALSE) != FALSE &&
          ShowOwnedPopups(host.window, TRUE) != FALSE && popup.visible(),
        "Temporary owner hide must restore live symbols");
    // Record a real displayed position, as the completed drag handler does.
    SymbolPanelTestAccess::rememberPosition(popup);
    RECT before{}; GetWindowRect(window, &before);
    const auto fonts = SymbolPanelTestAccess::fonts(popup);
    const auto dpi = SymbolPanelTestAccess::dpi(popup);
    Check(ShowOwnedPopups(host.window, FALSE) != FALSE, "Owner symbol hide failed");
    Check(!popup.visible(), "Owner did not temporarily hide symbols");
    popup.hide();
    popup.hide();
    Check(!IsWindow(window), "Suppressed symbol HWND was not retired");
    Check(SymbolPanelTestAccess::fonts(popup) == fonts,
        "Retiring suppressed symbols discarded font resources");
    for (HFONT font : fonts) Check(GetObjectType(font) == OBJ_FONT, "Retired symbols deleted a live font");
    Check(ShowOwnedPopups(host.window, TRUE) != FALSE, "Owner symbol restore failed");
    Check(!popup.visible(), "Explicitly hidden symbols returned on owner restore");
    Check(selections == 0, "Suppressed symbol panel dispatched stale selection");
    Check(popup.show(host.window, kAnchor, select), "Symbol panel did not reopen");
    window = SymbolPanelTestAccess::window(popup);
    RECT reopened{}; GetWindowRect(window, &reopened);
    Check(reopened.left == before.left && reopened.top == before.top &&
          SymbolPanelTestAccess::dpi(popup) == dpi,
        "Recreated symbols lost remembered position or DPI");
    CheckNoActivation(active, focused, window);
    firstItem = SymbolPanelTestAccess::item(popup);
    Check(firstItem && IsWindowEnabled(firstItem), "Recreated symbol item missing");
    SendMessageW(window, WM_COMMAND, MAKEWPARAM(100, BN_CLICKED),
        reinterpret_cast<LPARAM>(firstItem));
    Check(selections == 1 && popup.visible(), "Recreated symbol callback must preserve the palette");
    CheckNoActivation(active, focused, window);
    Check(popup.show(host.window, kAnchor, select), "Symbol panel did not reopen before owner destruction");
    host.destroy();
    Check(!SymbolPanelTestAccess::window(popup), "Destroyed owner retained symbol HWND");
    Host replacement;
    Check(popup.show(replacement.window, kAnchor, select), "Symbols did not recreate for replacement owner");
    CheckNoActivation(replacement.window, replacement.edit, SymbolPanelTestAccess::window(popup));
    popup.hide();
    // Cancel before painting and with an owner-restore message already queued.
    Check(popup.show(replacement.window,kAnchor,select),"Delayed symbol panel show");
    window=SymbolPanelTestAccess::window(popup);
    Check(PostMessageW(window,WM_SHOWWINDOW,TRUE,SW_PARENTOPENING)!=FALSE,
        "Cannot queue owner restore for symbols");
    popup.hide(); PumpMessages();
    Check(!IsWindow(window) && !SymbolPanelTestAccess::window(popup) && selections==1,
        "Queued owner restore retained canceled symbols or selected stale text");
    Check(popup.show(replacement.window,kAnchor,select),"Reopen canceled symbols");
    window=SymbolPanelTestAccess::window(popup);
    Check(UpdateWindow(window)!=FALSE && IsWindowVisible(window),"Recreated symbols did not paint");
    popup.hide();
}

void SymbolZOrder() {
    Host host;
    SymbolPanel popup;
    Check(popup.show(host.edit,kAnchor,[](const std::wstring&){}),"Symbol z-order panel show");
    const HWND window=SymbolPanelTestAccess::window(popup);
    const auto topmost=[&] { return (GetWindowLongPtrW(window,GWL_EXSTYLE)&WS_EX_TOPMOST)!=0; };
    Check(topmost(),"New symbol panel must be topmost");
    constexpr UINT flags=SWP_NOACTIVATE|SWP_NOMOVE|SWP_NOSIZE;
    Check(SetWindowPos(host.window,HWND_NOTOPMOST,0,0,0,0,flags)!=FALSE,"Owner z-order update failed");
    Check(topmost(),"Owner z-order update demoted the live symbol panel");
    Check(!(GetWindowLongPtrW(host.window,GWL_EXSTYLE)&WS_EX_TOPMOST),"Palette promoted the editor itself to topmost");
    CheckNoActivation(host.window,host.edit,window);
}

void LightDismissEvents() {
    const auto hook=SetWinEventHook(EVENT_OBJECT_IME_SHOW,EVENT_OBJECT_IME_CHANGE,nullptr,
        RecordImeEvent,GetCurrentProcessId(),GetCurrentThreadId(),WINEVENT_OUTOFCONTEXT);
    Check(hook!=nullptr,"Cannot observe IME light-dismiss notifications");
    Host host;
    {
        CandidateWindow popup; popup.show(host.window,kAnchor,kCandidates,0);
        const HWND window=PopupLifecycleTestAccess::window(popup);
        Check(EventCount(EVENT_OBJECT_IME_SHOW,window)==1,"Candidate missing SHOW event");
        RECT moved=kAnchor; moved.left+=20; moved.right+=20;
        popup.show(host.window,moved,kCandidates,1);
        Check(EventCount(EVENT_OBJECT_IME_SHOW,window)==1,"Candidate update repeated SHOW event");
        Check(EventCount(EVENT_OBJECT_IME_CHANGE,window)>=1,"Candidate move missing CHANGE event");
        ShowOwnedPopups(host.window,FALSE);
        Check(EventCount(EVENT_OBJECT_IME_HIDE,window)==1,"Owner-hidden candidate missing HIDE event");
        ShowOwnedPopups(host.window,TRUE);
        Check(EventCount(EVENT_OBJECT_IME_SHOW,window)==2,"Owner-restored candidate missing SHOW event");
        popup.hide();
        Check(EventCount(EVENT_OBJECT_IME_HIDE,window)==2,"Canceled candidate missing HIDE event");
    }
    imeEvents.clear();
    {
        SymbolPanel popup;
        Check(popup.show(host.window,kAnchor,[](const std::wstring&){}),"Symbol event panel show");
        const HWND window=SymbolPanelTestAccess::window(popup);
        Check(EventCount(EVENT_OBJECT_IME_SHOW,window)==1,"Symbols missing SHOW event");
        RECT bounds{}; GetWindowRect(window,&bounds);
        SetWindowPos(window,nullptr,bounds.left+10,bounds.top+10,0,0,SWP_NOACTIVATE|SWP_NOSIZE|SWP_NOZORDER);
        Check(EventCount(EVENT_OBJECT_IME_CHANGE,window)>=1,"Symbol move missing CHANGE event");
        ShowOwnedPopups(host.window,FALSE);
        Check(EventCount(EVENT_OBJECT_IME_HIDE,window)==1,"Owner-hidden symbols missing HIDE event");
        ShowOwnedPopups(host.window,TRUE);
        Check(EventCount(EVENT_OBJECT_IME_SHOW,window)==2,"Owner-restored symbols missing SHOW event");
        popup.hide();
        Check(EventCount(EVENT_OBJECT_IME_HIDE,window)==2,"Canceled symbols missing HIDE event");
    }
    UnhookWinEvent(hook);
}
}  // namespace

int main(int argc, char** argv) {
    try {
        KeyKey::WindowsTsf::g_module = GetModuleHandleW(nullptr);
        // Keep popup preferences and panel positions outside the user's profile.
        const auto directory = std::filesystem::current_path() /
            (L"popup-lifecycle-test-profile-" + std::to_wstring(GetCurrentProcessId()));
        std::filesystem::create_directories(directory);
        Check(SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR", directory.c_str()) != FALSE,
            "Cannot isolate popup test preferences");
        if (argc==2 && std::string(argv[1])=="--candidate-theme") { CandidateThemes(); return 0; }
        CandidateLifecycle();
        SymbolLifecycle();
        SymbolZOrder();
        LightDismissEvents();
        std::cout << "Candidate and symbol popup native lifecycle checks passed\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
