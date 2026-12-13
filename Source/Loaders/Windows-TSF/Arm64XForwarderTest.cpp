#include "Arm64XForwarder.h"
#include "Guids.h"
#include <iostream>

using namespace KeyKey::WindowsTsf;

namespace {
void Check(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
void Rejected(const std::vector<std::uint8_t>& file) {
    try { Arm64X::Verify(file); }
    catch (const std::exception&) { return; }
    throw std::runtime_error("Accepted a damaged router");
}
void Structure(const std::filesystem::path& path) {
    const auto file = Arm64X::Read(path);
    Arm64X::Verify(file);
    auto bad = file;
    bad[0] = 0; Rejected(bad);
    const auto mapped = Arm64X::Map(file);
    bad = file; bad[mapped.nt + 4] = 0x64; bad[mapped.nt + 5] = 0x86; Rejected(bad);
    for (const auto* target : {"KeyKeyTsf_arm64.DllGetClassObject", "KeyKeyTsf_x64.DllGetClassObject"}) {
        bad = file;
        const auto begin = std::search(bad.begin(), bad.end(), target, target + std::strlen(target));
        Check(begin != bad.end(), "Missing forwarded class factory");
        *begin = 'X'; Rejected(bad);
    }
    bad.assign(file.begin(), file.begin() + file.size() / 2); Rejected(bad);
    std::cout << "Verified both router export views and rejected damaged PE/forward targets\n";
}

struct RegistryIsolation {
    HKEY root = nullptr, machine = nullptr, user = nullptr;
    std::wstring path;
    RegistryIsolation() {
        GUID id{}; Check(SUCCEEDED(CoCreateGuid(&id)), "isolation GUID");
        wchar_t text[40]{}; StringFromGUID2(id, text, 40);
        path = L"Software\\KeyKeyArm64XIsolation\\" + std::wstring(text);
        try {
            Check(RegCreateKeyExW(HKEY_CURRENT_USER, path.c_str(), 0, nullptr, 0, KEY_ALL_ACCESS,
                nullptr, &root, nullptr) == ERROR_SUCCESS, "isolation root");
            Check(RegCreateKeyExW(root, L"Machine", 0, nullptr, 0, KEY_ALL_ACCESS,
                nullptr, &machine, nullptr) == ERROR_SUCCESS, "isolation machine");
            Check(RegCreateKeyExW(root, L"User", 0, nullptr, 0, KEY_ALL_ACCESS,
                nullptr, &user, nullptr) == ERROR_SUCCESS, "isolation user");
            Check(RegOverridePredefKey(HKEY_LOCAL_MACHINE, machine) == ERROR_SUCCESS, "override machine");
            Check(RegOverridePredefKey(HKEY_CURRENT_USER, user) == ERROR_SUCCESS, "override user");
        } catch (...) { Reset(); throw; }
    }
    void Reset() {
        RegOverridePredefKey(HKEY_LOCAL_MACHINE, nullptr);
        RegOverridePredefKey(HKEY_CURRENT_USER, nullptr);
        if (user) RegCloseKey(user);
        if (machine) RegCloseKey(machine);
        if (root) RegCloseKey(root);
        root = machine = user = nullptr;
        if (!path.empty()) RegDeleteTreeW(HKEY_CURRENT_USER, path.c_str());
        path.clear();
    }
    ~RegistryIsolation() { Reset(); }
};

void Runtime(const std::filesystem::path& path) {
    const HRESULT initialized = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    Check(SUCCEEDED(initialized), "initialize COM");
    HMODULE module = nullptr;
    try {
        RegistryIsolation isolated;
        module = LoadLibraryExW(path.c_str(), nullptr,
            LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
        Check(module != nullptr, "load router on Windows on Arm");
        std::wstring expected;
#if defined(_M_ARM64)
        expected = L"KeyKeyTsf_arm64.dll";
#elif defined(_M_X64)
        expected = L"KeyKeyTsf_x64.dll";
#else
        throw std::runtime_error("Runtime router smoke requires a 64-bit consumer");
#endif
        for (const auto* name : Arm64X::kExports) {
            const auto address = GetProcAddress(module, name);
            HMODULE owner = nullptr;
            Check(address && GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, reinterpret_cast<const wchar_t*>(address), &owner),
                "resolve router export");
            wchar_t filename[32768]{}; Check(GetModuleFileNameW(owner, filename, 32768) != 0, "implementation path");
            Check(_wcsicmp(std::filesystem::path(filename).filename().c_str(), expected.c_str()) == 0,
                "router selected incorrect implementation");
        }
        using Factory = HRESULT(__stdcall*)(REFCLSID, REFIID, void**);
        using Unload = HRESULT(__stdcall*)();
        auto factoryFunction = reinterpret_cast<Factory>(GetProcAddress(module, "DllGetClassObject"));
        auto unload = reinterpret_cast<Unload>(GetProcAddress(module, "DllCanUnloadNow"));
        IClassFactory* factory = nullptr;
        Check(SUCCEEDED(factoryFunction(kTextServiceClsid, IID_IClassFactory, reinterpret_cast<void**>(&factory))),
            "forwarded class factory");
        Check(unload() == S_FALSE, "live factory must prevent unload");
        IUnknown* service = nullptr;
        const auto created = factory->CreateInstance(nullptr, IID_IUnknown, reinterpret_cast<void**>(&service));
        factory->Release();
        Check(SUCCEEDED(created) && service, "forwarded COM service");
        Check(unload() == S_FALSE, "live service must prevent unload");
        service->Release();
        Check(unload() == S_OK, "released service must permit unload");

        using Register = HRESULT(__stdcall*)(const wchar_t*, DWORD*);
        using Query = HRESULT(__stdcall*)(DWORD*);
        using Restore = HRESULT(__stdcall*)(DWORD);
        using Unregister = HRESULT(__stdcall*)();
        const auto registration = reinterpret_cast<Register>(GetProcAddress(module, "KeyKeyRegisterTsfStateForArm64"));
        const auto query = reinterpret_cast<Query>(GetProcAddress(module, "KeyKeyQueryTsfState"));
        const auto restore = reinterpret_cast<Restore>(GetProcAddress(module, "KeyKeyRestoreTsfState"));
        const auto remove = reinterpret_cast<Unregister>(GetProcAddress(module, "DllUnregisterServer"));
        DWORD stage = 99, mask = 99;
        Check(FAILED(registration(nullptr, &stage)) && stage == 0, "reject null router path");
        const auto wrongName = path.parent_path() / L"KeyKeyTsf.dll";
        Check(FAILED(registration(wrongName.c_str(), &stage)), "reject implementation registration override");
        const auto wrongDirectory = path.parent_path().parent_path() / path.filename();
        Check(FAILED(registration(wrongDirectory.c_str(), &stage)), "reject router outside package");
        Check(SUCCEEDED(query(&mask)) && mask == 0, "invalid overrides changed TSF state");
        Check(SUCCEEDED(registration(path.c_str(), &stage)), "explicit router registration");
        wchar_t clsid[40]{}; StringFromGUID2(kTextServiceClsid, clsid, 40);
        const auto key = L"Software\\Classes\\CLSID\\" + std::wstring(clsid) + L"\\InprocServer32";
        wchar_t registered[32768]{}; DWORD size = sizeof(registered);
        Check(RegGetValueW(HKEY_LOCAL_MACHINE, key.c_str(), nullptr, RRF_RT_REG_SZ, nullptr,
            registered, &size) == ERROR_SUCCESS && _wcsicmp(registered, path.c_str()) == 0,
            "COM must register the router");
        Check(SUCCEEDED(query(&mask)) && mask == 0x1f01, "router TSF definitions");
        Check(SUCCEEDED(registration(path.c_str(), &stage)), "idempotent router registration");
        Check(SUCCEEDED(restore(0)), "restore isolated TSF state");
        Check(SUCCEEDED(query(&mask)) && mask == 0, "router rollback left definitions");
        Check(SUCCEEDED(registration(path.c_str(), &stage)), "router reinstall");
        Check(SUCCEEDED(remove()), "router uninstall path comparison");
        Check(SUCCEEDED(query(&mask)) && mask == 0, "router uninstall left definitions");
        FreeLibrary(module); module = nullptr;
        std::cout << "Verified native loader selection, COM lifetime and isolated router registration\n";
    } catch (...) {
        if (module) FreeLibrary(module);
        CoUninitialize(); throw;
    }
    CoUninitialize();
}
}

int wmain(int argc, wchar_t** argv) {
    try {
        if (argc < 2 || argc > 3) throw std::runtime_error("Expected router path [--runtime]");
        const auto path = std::filesystem::absolute(argv[1]).lexically_normal();
        Structure(path);
        if (argc == 3) {
            Check(std::wstring(argv[2]) == L"--runtime", "Unknown test mode");
            Runtime(path);
        }
        return 0;
    } catch (const std::exception& error) { std::cerr << error.what() << '\n'; return 1; }
}
