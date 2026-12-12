// Shift-only gesture tracking shared by the macOS IMK frontend and tests.
#pragma once
#include <cmath>
#include <string>

struct IMKShiftTap {
    enum Result { None, Pressed, Cancelled, Tap, LongPress };
    bool shiftDown = false;
    bool pending = false;
    unsigned short keyCode = 0;
    double startedAt = 0;
    double elapsed = 0;
    int timeoutMilliseconds = 300;

    static int timeoutForPreference(const std::string& value) {
        if (value == "unlimited") return 0;
        if (value == "500") return 500;
        if (value == "1000") return 1000;
        if (value == "5000") return 5000;
        return 300;
    }

    void reset() { *this = IMKShiftTap(); }

    Result flagsChanged(unsigned short code, bool shift, bool otherModifiers, double time, int timeout = 300) {
        const bool wasDown = shiftDown;
        shiftDown = shift;
        if (code != 56 && code != 60) {
            return cancel();
        }
        if (shift && !wasDown) {
            keyCode = code;
            startedAt = time;
            timeoutMilliseconds = timeout;
            pending = !otherModifiers;
            return pending ? Pressed : Cancelled;
        }
        if (!shift && wasDown) {
            const bool valid = pending && !otherModifiers && code == keyCode;
            pending = false;
            elapsed = time - startedAt;
            if (!valid || !std::isfinite(elapsed) || elapsed < 0) return Cancelled;
            return !timeoutMilliseconds || elapsed <= timeoutMilliseconds / 1000.0 ? Tap : LongPress;
        }
        // Some hosts deliver each flagsChanged transition twice. Preserve the
        // original press time and cancelled state; a duplicate must not re-arm
        // a gesture or turn a long press into a tap. The other Shift still cancels.
        if (shift && wasDown && code == keyCode && !otherModifiers)
            return None;
        return cancel();
    }

    Result cancel() {
        const bool hadPending = pending;
        pending = false;
        return hadPending ? Cancelled : None;
    }
};
