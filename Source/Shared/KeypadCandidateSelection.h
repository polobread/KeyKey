// Copyright (c) 2026 Chui-Ping Cheng. MIT License.
#pragma once
#include <optional>
#include <string_view>

namespace KeyKey {
enum class KeypadSelectionMethod { Other, Traditional, Cangjie, Simplex, Smart };

// The frontend has already identified a real keypad digit, not a number-row key.
// An absent lock state means that the platform cannot report Num Lock.
inline int KeypadCandidateIndex(bool enabled, KeypadSelectionMethod method,
    std::string_view smartKeys, std::optional<bool> numLock, char digit) {
    if (!enabled || (numLock.has_value() && !*numLock) || digit < '1' || digit > '9') return -1;
    if (method == KeypadSelectionMethod::Traditional || method == KeypadSelectionMethod::Cangjie ||
        method == KeypadSelectionMethod::Simplex) return digit - '1';
    if (method == KeypadSelectionMethod::Smart && smartKeys == "12345678" && digit <= '8') return digit - '1';
    return -1;
}
} // namespace KeyKey
