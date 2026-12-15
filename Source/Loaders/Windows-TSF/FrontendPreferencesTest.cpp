#include "FrontendSettings.h"
#include "PVPropertyList.h"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <chrono>
#include <stdexcept>

using namespace KeyKey::WindowsTsf;
static void Check(bool value, const char* message) { if (!value) throw std::runtime_error(message); }
static std::string Read(const std::wstring& path) {
    std::ifstream input(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}
int main() {
    wchar_t temp[MAX_PATH]{};
    GetTempPathW(MAX_PATH, temp);
    const auto directory = std::wstring(temp) + L"keykey-preferences-" + std::to_wstring(GetCurrentProcessId());
    std::filesystem::create_directories(directory);
    SetEnvironmentVariableW(L"KEYKEY_TSF_TEST_PROFILE_DIR", directory.c_str());
    int result = 0;
    try {
        const auto loader = LoaderPreferencesPath();
        Check(!LoadFrontendSettings().shiftFollowsCapsLock && LoadFrontendSettings().candidateTheme == CandidateTheme::System,
            "Shift letter case must default off and candidate theme must follow Windows");
        for (bool enabled : {false, true}) {
            for (const auto& value : {std::pair<const char*, CandidateTheme>{"system", CandidateTheme::System},
                    {"light", CandidateTheme::Light}, {"dark", CandidateTheme::Dark}, {"invalid", CandidateTheme::System}}) {
                { std::ofstream out(loader); out << "<plist><dict><key>ShiftFollowsCapsLock</key><string>"
                    << (enabled ? "true" : "false") << "</string><key>CandidateWindowTheme</key><string>"
                    << value.first << "</string></dict></plist>"; }
                Check(LoadFrontendSettings().shiftFollowsCapsLock == enabled && LoadFrontendSettings().candidateTheme == value.second,
                    "Shift case/theme preference readback or fallback failed");
            }
        }
        Check(!LoadFrontendSettings().useKeypadForCandidateSelection, "Keypad selection defaults off");
        for (bool enabled : {false, true}) {
            { std::ofstream out(loader); out << "<plist><dict><key>UseKeypadForCandidateSelection</key><string>"
                << (enabled ? "true" : "false") << "</string></dict></plist>"; }
            Check(LoadFrontendSettings().useKeypadForCandidateSelection == enabled, "Keypad selection preference readback");
        }
        Check(LoadFrontendSettings().toggleWithShift && LoadFrontendSettings().shiftToggleTimeoutMilliseconds == 300,
              "Shift must default to enabled with a 300ms limit");
        for (const auto& value : {std::pair<const char*, DWORD>{"300", 300}, {"500", 500}, {"1000", 1000},
                {"5000", 5000}, {"unlimited", 0}, {"", 300}, {"0", 300}, {"-1", 300}, {"0.5", 300}, {"invalid", 300}}) {
            for (bool enabled : {false, true}) {
                { std::ofstream out(loader); out << "<plist><dict><key>ToggleInputModeWithShift</key><string>"
                    << (enabled ? "true" : "false") << "</string><key>ShiftToggleTimeoutMilliseconds</key><string>"
                    << value.first << "</string></dict></plist>"; }
                Check(LoadFrontendSettings().toggleWithShift == enabled &&
                      LoadFrontendSettings().shiftToggleTimeoutMilliseconds == value.second,
                      "Shift toggle/time preference not normalized correctly");
            }
        }
        const auto smart = SmartMandarinPreferencesPath();
        Check(LoadFrontendSettings().defaultChineseMode, "Missing startup preference must default to Chinese");
        Check(LoadFrontendSettings().symbolPanelShortcutEnabled, "Symbol shortcut must default to enabled");
        Check(LoadFrontendSettings().ignoreCapsLockInChinese, "Windows must ignore Caps Lock in Chinese by default");
        for (const auto* value : {"false", "true"}) {
            { std::ofstream out(loader); out << "<plist><dict><key>IgnoreCapsLockInChinese</key><string>"
                << value << "</string></dict></plist>"; }
            Check(LoadFrontendSettings().ignoreCapsLockInChinese == (std::string(value) == "true"),
                  "Chinese Caps Lock preference not read");
        }
        for (const auto* value : {"false", "true"}) {
            { std::ofstream out(loader); out << "<plist><dict><key>SymbolPanelShortcutEnabled</key><string>"
                << value << "</string></dict></plist>"; }
            Check(LoadFrontendSettings().symbolPanelShortcutEnabled == (std::string(value) == "true"),
                  "Symbol shortcut preference not read");
        }
        const auto checkScale = [&](const char* saved, int expected) {
            { std::ofstream out(loader); out << "<plist><dict><key>CandidateWindowScalePercent</key><string>"
                << saved << "</string></dict></plist>"; }
            Check(LoadFrontendSettings().candidateScalePercent == expected,
                  "Candidate window scale was not applied correctly");
        };
        for (int percent : {70, 80, 110, 120, 130, 300}) {
            checkScale(std::to_string(percent).c_str(), percent);
        }
        checkScale("350", 300);
        checkScale("system", 0);
        checkScale("69", 0);
        for (const auto* value : {"English", "Chinese", "invalid", ""}) {
            { std::ofstream out(loader); out << "<plist><dict><key>DefaultInputMode</key><string>"
                << value << "</string></dict></plist>"; }
            Check(LoadFrontendSettings().defaultChineseMode == (std::string(value) != "English"),
                  "Startup mode must accept English and fall back to Chinese");
        }
        { std::ofstream out(loader); out << "<plist version=\"1.0\"><dict>"
            "<key>HighlightColor</key><string>Green</string>"
            "<key>ModulesSuppressedFromUI</key><array><string>TraditionalMandarin</string></array>"
            "<key>RetainedText</key><string>A&amp;B&lt;C</string>"
            "</dict></plist>"; }
        const std::string smartXml = "<plist version=\"1.0\"><dict><key>CandidateSelectionKeys</key>"
            "<string>1234567&amp;</string></dict></plist>";
        { std::ofstream out(smart); out << smartXml; }
        const auto future = std::filesystem::file_time_type::clock::now() + std::chrono::hours(24);
        std::filesystem::last_write_time(loader, future);
        Check(SaveSimplifiedOutputPreference(true), "First output preference save failed");
        const auto firstTime = std::filesystem::last_write_time(loader);
        Check(firstTime >= future + std::chrono::seconds(1), "Future timestamp did not advance");
        Check(LoadFrontendSettings().simplifiedChineseOutput, "Enabled output preference not read");
        Check(SaveSimplifiedOutputPreference(false), "Quick output preference save failed");
        Check(std::filesystem::last_write_time(loader) >= firstTime + std::chrono::seconds(1), "Quick toggle timestamp did not advance");
        Check(!LoadFrontendSettings().simplifiedChineseOutput, "Disabled output preference not read");
        Check(LoadFrontendSettings().highlightColor == L"Green" && !IsInputMethodVisible("TraditionalMandarin"),
            "Other loader preferences not preserved");
        std::unique_ptr<OpenVanilla::PVPlistValue> parsed(OpenVanilla::PVPropertyList::ParsePlistFromString(Read(loader).c_str()));
        Check(parsed && parsed->type() == OpenVanilla::PVPlistValue::Dictionary, "Saved loader XML invalid");
        Check(parsed->stringValueForKey("RetainedText") == "A&B<C", "XML entity value not preserved");
        Check(Read(smart) == smartXml && Read(loader).find("CandidateSelectionKeys") == std::string::npos,
            "Candidate keys changed or contaminated loader preferences");
        std::cout << "Frontend preference persistence and timestamps passed\n";
    } catch (const std::exception& error) { std::cerr << error.what() << '\n'; result = 1; }
    std::filesystem::remove_all(directory);
    return result;
}
