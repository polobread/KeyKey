#pragma once

#include <Windows.h>

#include <string>
#include <cstdint>
#include "SharedTableSettings.h"
#include "SharedRuntimePreferences.h"

namespace KeyKey::WindowsTsf {

enum class CandidateLayout {
    Vertical,
    Horizontal,
};

enum class CandidateTheme { System, Light, Dark };

struct FrontendSettings {
    CandidateLayout candidateLayout = CandidateLayout::Vertical;
    int candidateScalePercent = 0;
    std::wstring highlightColor = L"Default";
    CandidateTheme candidateTheme = CandidateTheme::System;
    bool toggleWithShift = true;
    DWORD shiftToggleTimeoutMilliseconds = 300; // Zero means unlimited.
    bool toggleWithControlBackslash = true;
    bool symbolPanelShortcutEnabled = true;
    bool ignoreCapsLockInChinese = true;
    bool shiftFollowsCapsLock = false;
    bool useKeypadForCandidateSelection = false;
    bool consumeCandidateEscapeUntilRelease = false;
    bool playSoundOnTypingError = true;
    bool simplifiedChineseOutput = false;
    bool defaultChineseMode = true;
};

struct DiagnosticSession {
    std::int64_t startedAt = 0;
    std::int64_t expiresAt = 0;
    bool activeAt(std::int64_t now) const;
};
std::wstring DiagnosticSettingsPath();
DiagnosticSession LoadDiagnosticSession();

std::wstring SettingsDirectory();
void MigrateLegacyPreferences();
std::wstring LoaderPreferencesPath();
std::wstring TraditionalMandarinPreferencesPath();
std::wstring SmartMandarinPreferencesPath();
std::wstring AssociatedPhrasePreferencesPath();

FrontendSettings LoadFrontendSettings();
UINT ContentDpiForScale(UINT hostDpi, HMONITOR monitor, int scalePercent);
bool SaveSimplifiedOutputPreference(bool enabled);
TablePreviewSettings LoadTablePreviewSettings(bool simplex = false);
bool SyncTablePreviewSettings(SharedTableSettings& shared, TfClientId client, bool immersive, bool simplex = false);
std::wstring RuntimePreferencesSnapshot();
bool SyncRuntimePreferences(SharedRuntimePreferences& shared, TfClientId client, bool immersive);
std::string SmartMandarinSettingsSignature();
std::string LoadInputMethodPreference(const std::string& fallback);
bool IsInputMethodVisible(const char* identifier);
COLORREF HighlightColorValue(const std::wstring& name);

}  // namespace KeyKey::WindowsTsf
