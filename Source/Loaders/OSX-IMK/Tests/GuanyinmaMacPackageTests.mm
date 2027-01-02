// Copyright (c) 2026 Chui-Ping Cheng. MIT License.
// Standalone Rust package/FE contracts; no installed IMK or preference domain.
#import <Foundation/Foundation.h>
#ifdef KEYKEY_TEST_CONTEXT_MODEL
#import <CommonCrypto/CommonDigest.h>
#endif
#include "GuanyinmaMacAdapter.h"
#include "../../../Shared/KeypadCandidateSelection.h"
#include "PVBasicKeyValueMapImpl.h"
#include "PVCandidate.h"
#include "PVLoaderService.h"
#include "PVTextBuffer.h"
#include <filesystem>
#include <iostream>
#include <memory>
#include <stdexcept>

using namespace OpenVanilla;
namespace fs = std::filesystem;
static size_t checks;
static void require(bool value, const std::string& message) {
    ++checks;
    if (!value) throw std::runtime_error(message);
}
class Harness {
public:
    PVLoaderService loader;
    PVCandidateService candidates;
    PVTextBuffer reading, composing;
    std::unique_ptr<OVEventHandlingContext> context;
    std::string committed;
    Harness() : loader("zh_TW"), candidates(&loader) {}
    ~Harness() { if (context) context->stopSession(&loader); }
    void install(OVModule* module) {
        context.reset(module->createContext());
        require(context != nullptr, "package always supplies a success or explicit error context");
        context->startSession(&loader);
    }
    bool press(unsigned code, bool consume = true) {
        auto key = loader.makeOVKey(code);
        bool handled = context->handleKey(&key, &reading, &composing, &candidates, &loader);
        if (consume) finishCommit();
        return handled;
    }
    void type(const std::string& text) { for (unsigned char key : text) press(key); }
    void finishCommit() {
        if (composing.isCommitted()) {
            committed += composing.composedCommittedText();
            composing.finishCommit();
        }
    }
    void choose(const std::string& text) {
        auto* panel = candidates.accessVerticalCandidatePanel();
        auto* list = panel->candidateList();
        for (size_t i = 0; i < list->size(); ++i) {
            if (list->candidateAtIndex(i) != text) continue;
            panel->hide(); panel->cancelEventHandler();
            require(context->candidateSelected(&candidates, text, i, &reading, &composing, &loader),
                    "native selected text/index reaches the Rust session");
            finishCommit();
            return;
        }
        throw std::runtime_error("expected package candidate: " + text);
    }
};
static std::unique_ptr<OVModule> input(OVModulePackage* package, size_t index, Harness& h,
    OVKeyValueMap* config = nullptr) {
    std::unique_ptr<OVModule> module(package->moduleAtIndex(index, &h.loader));
    OVPathInfo path;
    require(module && module->moduleInitialize(&path, &h.loader), "standalone module initializes without native DB services");
    PVBasicKeyValueMapImpl values;
    OVKeyValueMap defaults(&values);
    defaults.setKeyBoolValue("UseContextModel", false);
    module->loadConfig(config ? config : &defaults, &h.loader);
    return module;
}
static void testPackage(const fs::path& model, const fs::path& root) {
    std::unique_ptr<OVModulePackage> package(GuanyinmaCreateModulePackage(
        model.u8string(), (root / "package-users.db").u8string()));
    Harness service;
    OVPathInfo path;
    require(package->initialize(&path, &service.loader), "standalone package initializes");
    require(package->numberOfModules(&service.loader) == 5, "exactly four input methods and one associated FE");
    const char* ids[] = {"TraditionalMandarin", "SmartMandarin", "Generic-cj-cin", "Generic-simplex-cin"};
    const char* tc[] = {"傳統注音", "智慧注音", "倉頡（大字集）", "簡易（大字集）"};
    const char* english[] = {"Traditional Mandarin (Bopomofo)", "Smart Mandarin", "CangJie (Large Character Set)", "Simplex (Large Character Set)"};
    for (size_t i = 0; i < 4; ++i) {
        Harness h;
        auto module = input(package.get(), i, h);
        require(module->identifier() == ids[i] && module->isInputMethod(), "existing formal input identifier is retained");
        require(module->localizedName("zh_TW") == tc[i] && module->localizedName("zh-Hant") == tc[i], "existing Traditional Chinese module name is retained");
        require(module->localizedName("en") == english[i], "existing English module name is retained");
        h.install(module.get());
        if (i == 1) {
            h.type("su3cl3"); h.press(OVKeyCode::Return);
            require(h.committed == "你好", "standalone Smart module sends one exact native commit");
        } else if (i == 0) {
            h.type("su3");
            require(h.candidates.accessVerticalCandidatePanel()->candidatesPerPage() == 9, "absent Traditional selection keys use the desktop default");
            h.choose("你");
            require(h.committed == "你", "standalone Traditional module sends selected Chinese");
        } else {
            h.type("a"); h.press(OVKeyCode::Space);
            if (h.committed.empty()) h.choose("日");
            require(h.committed == "日", "standalone table module uses the shared model and sends selected Chinese");
        }
        h.press(OVKeyCode::Return);
        const std::string expected = i == 1 ? "你好" : i == 0 ? "你" : "日";
        require(h.committed == expected, "native commit is not replayed by the next event");
        h.context.reset();
        module->finalize();
    }
    require(package->moduleAtIndex(5, &service.loader) == nullptr &&
            package->moduleAtIndex(static_cast<size_t>(-1), &service.loader) == nullptr,
            "module bounds reject all indices beyond the fixed package");
    auto associated = input(package.get(), 4, service);
    require(associated->isAroundFilter() && associated->identifier() == "OVAFAssociatedPhrase",
            "associated phrase stays a native around-filter FE without a native SQL service");
    PVBasicKeyValueMapImpl values;
    OVKeyValueMap config(&values);
    config.setKeyBoolValue("UseContextModel", false);
    config.setKeyStringValue("UseGuanyinmaCore", "false");
    config.setKeyStringValue("UnrelatedPreference", "retained");
    auto smart = input(package.get(), 1, service, &config);
    smart->saveConfig(&config, &service.loader);
    require(config.stringValueForKey("UnrelatedPreference") == "retained" &&
            !config.hasKey("ComposingTextBufferSize"), "module does not rewrite FE preferences or persist missing defaults");
    service.install(smart.get()); service.type("su3cl3"); service.press(OVKeyCode::Return);
    require(service.committed == "你好", "obsolete core choice cannot select another engine");
    service.context.reset();
    package->finalize(); package->finalize();
    require(package->numberOfModules(&service.loader) == 0 && package->moduleAtIndex(0, &service.loader) == nullptr,
            "repeated package finalization is safe");
}
static void testFailure(const fs::path& model, const fs::path& root) {
    const fs::path missing = root / "missing-model.db";
    std::unique_ptr<OVModulePackage> broken(GuanyinmaCreateModulePackage(missing.u8string(),
        (root / "unavailable-users.db").u8string()));
    for (size_t i = 0; i < 4; ++i) {
        Harness h;
        auto module = input(broken.get(), i, h);
        h.install(module.get());
        require(h.loader.shouldBeep() && !h.loader.notifyMessage().empty(), "missing model reports an explicit native service error");
        h.type("a"); h.press(OVKeyCode::Return);
        require(h.committed.empty() && h.reading.isEmpty() && h.composing.isEmpty(), "failed Rust initialization never substitutes another engine or literal input");
    }
    require(!fs::exists(missing) && !fs::exists(root / "unavailable-users.db"), "failed input initialization never creates a replacement model or legacy profile");
    Harness h;
    std::unique_ptr<OVModulePackage> package(GuanyinmaCreateModulePackage(model.u8string(),
        (root / "invalid-config-users.db").u8string()));
    PVBasicKeyValueMapImpl values;
    OVKeyValueMap config(&values);
    config.setKeyBoolValue("UseContextModel", false);
    config.setKeyIntValue("ComposingTextBufferSize", 9);
    auto module = input(package.get(), 1, h, &config);
    h.install(module.get());
    require(h.loader.notifyMessage().size() == 1 && h.loader.notifyMessage()[0].find("10 and 20") != std::string::npos,
            "unsupported configuration is reported with its actual cause");
    h.context.reset();
    config.setKeyIntValue("ComposingTextBufferSize", 10); module->loadConfig(&config, &h.loader);
    h.loader.resetState(); h.install(module.get()); h.type("su3cl3"); h.press(OVKeyCode::Return);
    require(h.committed == "你好" && h.loader.notifyMessage().empty(), "corrected configuration creates a Rust session without fallback state");
}
static void testSmartToneOmissionPreference(const fs::path& model, const fs::path& root) {
    Harness h;
    std::unique_ptr<OVModulePackage> package(GuanyinmaCreateModulePackage(model.u8string(),
        (root / "omit-tone-users.db").u8string()));
    PVBasicKeyValueMapImpl values;
    OVKeyValueMap config(&values);
    config.setKeyBoolValue("UseContextModel", false);
    auto module = input(package.get(), 1, h, &config);
    h.install(module.get());

    h.type("su");
    require(!h.reading.isEmpty() && h.composing.isEmpty(), "missing omission setting preserves ordinary phonetic input");
    config.setKeyBoolValue("OmitTone", true);
    module->loadConfig(&config, &h.loader);
    h.type("3");
    h.press(OVKeyCode::Return);
    require(h.committed == "你", "loading the setting preserves the in-progress reading");

    h.type("sucl");
    h.press(OVKeyCode::Return);
    require(h.committed == "你你好", "the existing context picks up the saved omission setting");
    h.type("su3cl3");
    h.press(OVKeyCode::Return);
    require(h.committed == "你你好你好", "explicit tones still work with native omission enabled");

    config.setKeyBoolValue("ShowCandidateListWithSpace", false);
    module->loadConfig(&config, &h.loader);
    h.type("ejo2u/u.cp2jia8");
    h.press(OVKeyCode::Space);
    require(h.committed == "你你好你好", "Space keeps the phrase composing without an early host commit");
    h.press(OVKeyCode::Space);
    h.press(OVKeyCode::Return);
    require(h.committed.size() >= 2 && h.committed.back() == ' '
            && h.committed[h.committed.size() - 2] != ' ',
            "Space specifies the last first tone, then inserts exactly one literal blank");

    config.setKeyBoolValue("OmitTone", false);
    module->loadConfig(&config, &h.loader);
    h.type("su");
    require(!h.reading.isEmpty() && h.composing.isEmpty(), "disabling omission restores ordinary phonetic input");
}
static void testPendingHostCommit(const fs::path& model, const fs::path& root) {
    Harness h;
    std::unique_ptr<OVModulePackage> package(GuanyinmaCreateModulePackage(model.u8string(),
        (root / "pending-commit-users.db").u8string()));
    PVBasicKeyValueMapImpl values;
    OVKeyValueMap config(&values);
    config.setKeyBoolValue("UseContextModel", false);
    auto module = input(package.get(), 1, h, &config);
    h.install(module.get()); h.type("su3cl3"); h.press(OVKeyCode::Return, false);
    require(h.composing.isCommitted() && h.composing.composedCommittedText() == "你好",
            "native host still owns an unconsumed commit");
    config.setKeyIntValue("ComposingTextBufferSize", 9); module->loadConfig(&config, &h.loader);
    h.loader.resetState(); h.context->stopSession(&h.loader); h.context->startSession(&h.loader);
    require(!h.loader.shouldBeep(), "lifecycle activation does not change configuration before the host boundary");
    h.press(OVKeyCode::Esc, false);
    require(!h.loader.shouldBeep() && h.composing.composedCommittedText() == "你好",
            "pending native commit defers changed configuration without replaying text");
    h.finishCommit(); h.press(OVKeyCode::Esc);
    require(h.loader.shouldBeep() && h.committed == "你好",
            "next empty native boundary reports rejected configuration and preserves one exact host commit");
    h.loader.resetState(); h.press(OVKeyCode::Esc);
    require(!h.loader.shouldBeep(), "rejected preference generation is reported once");
}
static void testKeypadSelectionPolicy() {
    using namespace KeyKey;
    for (char digit = '1'; digit <= '9'; ++digit) {
        for (auto method : {KeypadSelectionMethod::Traditional, KeypadSelectionMethod::Cangjie, KeypadSelectionMethod::Simplex}) {
            require(KeypadCandidateIndex(true, method, "asdfghjk", std::nullopt, digit) == digit - '1', "Mac candidate selection uses unknown lock state");
            require(KeypadCandidateIndex(false, method, "12345678", true, digit) == -1, "All methods require opt-in");
            require(KeypadCandidateIndex(true, method, "12345678", false, digit) == -1, "All methods require available Num Lock on");
        }
        require(KeypadCandidateIndex(true, KeypadSelectionMethod::Smart, "12345678", true, digit) == (digit <= '8' ? digit - '1' : -1), "Smart numeric selection has eight positions");
        require(KeypadCandidateIndex(true, KeypadSelectionMethod::Smart, "12345678", false, digit) == -1, "Known Num Lock off preserves keypad behavior");
        for (auto keys : {"asdfghjk", "asdfzxcv", "123456789"})
            require(KeypadCandidateIndex(true, KeypadSelectionMethod::Smart, keys, std::nullopt, digit) == -1, "Non-numeric-eight bindings preserve keypad behavior");
        require(KeypadCandidateIndex(false, KeypadSelectionMethod::Traditional, "", true, digit) == -1, "Keypad selection requires opt-in");
        require(KeypadCandidateIndex(true, KeypadSelectionMethod::Other, "12345678", true, digit) == -1, "Other input methods retain keypad behavior");
    }
    require(KeypadCandidateIndex(true, KeypadSelectionMethod::Traditional, "", std::nullopt, '0') == -1, "Keypad zero is never candidate selection");
}

#ifdef KEYKEY_TEST_CONTEXT_MODEL
static void testContextModel(const fs::path& model, const fs::path& root) {
    const std::string keys = "y94rm,62u/4fu/ vu3b4fu6";
    auto sample = [&](bool enabled, bool omitPreference) {
        Harness h;
        auto package = std::unique_ptr<OVModulePackage>(GuanyinmaCreateModulePackage(
            model.u8string(), (root / (enabled ? "context-on.db" : "context-off.db")).u8string()));
        PVBasicKeyValueMapImpl values; OVKeyValueMap config(&values);
        if (!omitPreference) config.setKeyBoolValue("UseContextModel", enabled);
        auto module = input(package.get(), 1, h, &config); h.install(module.get());
        h.type(keys); h.press(OVKeyCode::Return);
        require(h.committed == (enabled ? "再決定清洗日期" : "在決定清洗日期"),
                "actual adapter opt-in changes the same-reading composing result");
        require(h.loader.notifyMessage().empty(), "valid bundled model loads without a failure notification");
    };
    sample(false,false); sample(true,false); sample(true,true);
    Harness h;
    auto package = std::unique_ptr<OVModulePackage>(GuanyinmaCreateModulePackage(
        model.u8string(), (root / "context-refresh.db").u8string()));
    PVBasicKeyValueMapImpl values; OVKeyValueMap config(&values);
    auto module=input(package.get(),1,h,&config);h.install(module.get());
    h.type("y94");
    config.setKeyBoolValue("UseContextModel",false);module->loadConfig(&config,&h.loader);
    h.type("rm,62u/4fu/ vu3b4fu6");h.press(OVKeyCode::Return);
    require(h.committed=="再決定清洗日期","turning off waits for the old composition to finish");
    h.type(keys);h.press(OVKeyCode::Return,false);
    require(h.composing.composedCommittedText()=="在決定清洗日期","new idle session respects the saved opt-out");
    config.setKeyBoolValue("UseContextModel",true);module->loadConfig(&config,&h.loader);
    h.press(OVKeyCode::Esc,false);
    require(h.composing.composedCommittedText()=="在決定清洗日期","a pending host commit defers re-enabling");
    h.finishCommit();h.type(keys);h.press(OVKeyCode::Return);
    require(h.committed=="再決定清洗日期在決定清洗日期再決定清洗日期","preference changes never replay or lose a host commit");

    NSString* directory = [[[NSBundle mainBundle] resourcePath] stringByAppendingPathComponent:@"context-small"];
    NSString* path = [directory stringByAppendingPathComponent:@"model.json"];
    NSString* manifestPath = [directory stringByAppendingPathComponent:@"manifest.json"];
    NSData* original = [NSData dataWithContentsOfFile:path];
    NSData* originalManifest = [NSData dataWithContentsOfFile:manifestPath];
    require(original && originalManifest,"test bundle has isolated copies of both resources");
    for (int kind=0;kind<4;++kind) {
        if (kind==0) [[NSFileManager defaultManager] removeItemAtPath:path error:nil];
        if (kind==1) {
            NSMutableData* bad=[NSMutableData dataWithData:original];
            static_cast<unsigned char*>(bad.mutableBytes)[0]=' ';
            require([bad writeToFile:path atomically:YES],"write same-size hash-mismatch fixture");
        }
        if (kind==2) {
            NSData* bad=[@"{}" dataUsingEncoding:NSUTF8StringEncoding];
            require([bad writeToFile:path atomically:YES],"write invalid model schema fixture");
            NSMutableDictionary* manifest=[NSMutableDictionary dictionaryWithDictionary:
                [NSJSONSerialization JSONObjectWithData:originalManifest options:0 error:nil]];
            unsigned char hash[CC_SHA256_DIGEST_LENGTH];CC_SHA256(bad.bytes,static_cast<CC_LONG>(bad.length),hash);
            NSMutableString* sha=[NSMutableString string];
            for (unsigned char c:hash) [sha appendFormat:@"%02x",c];
            [manifest setObject:sha forKey:@"sha256"];[manifest setObject:@2 forKey:@"bytes"];
            require([[NSJSONSerialization dataWithJSONObject:manifest options:0 error:nil] writeToFile:manifestPath atomically:YES],
                "fixture identity passes file checks but fails Rust schema checks");
        }
        if (kind==3) {
            require([original writeToFile:path atomically:YES],"restore model fixture");
            require([@"{\"file\":\"model.json\",\"bytes\":[],\"sha256\":\"bad\"}" writeToFile:manifestPath atomically:YES encoding:NSUTF8StringEncoding error:nil],
                "write malformed manifest fixture");
        }
        Harness broken;PVBasicKeyValueMapImpl bvalues;OVKeyValueMap bconfig(&bvalues);
        auto bpackage=std::unique_ptr<OVModulePackage>(GuanyinmaCreateModulePackage(
            model.u8string(),(root/("context-bad-"+std::to_string(kind)+".db")).u8string()));
        auto bmodule=input(bpackage.get(),1,broken,&bconfig);broken.install(bmodule.get());
        require(broken.loader.notifyMessage().size()==1,"optional model failure reports once");
        broken.type(keys);broken.press(OVKeyCode::Return);
        require(broken.committed=="在決定清洗日期" && broken.loader.notifyMessage().size()==1,
                "missing or invalid optional model preserves the existing core input path without notification loops");
        require([original writeToFile:path atomically:YES] && [originalManifest writeToFile:manifestPath atomically:YES],
                "restore isolated resources after failure case");
    }
}
#endif
int main(int argc, char** argv) {
    @autoreleasepool {
        try {
            if (argc != 3) throw std::runtime_error("expected model and scratch paths");
            testKeypadSelectionPolicy();
            testPackage(argv[1], argv[2]);
            testFailure(argv[1], argv[2]);
            testSmartToneOmissionPreference(argv[1], argv[2]);
#ifdef KEYKEY_TEST_CONTEXT_MODEL
            testContextModel(argv[1], argv[2]);
#endif
            testPendingHostCommit(argv[1], argv[2]);
            std::cout << "Guanyinma macOS package: " << checks << " checks passed.\n";
            return 0;
        } catch (const std::exception& error) { std::cerr << error.what() << '\n'; return 1; }
    }
}
