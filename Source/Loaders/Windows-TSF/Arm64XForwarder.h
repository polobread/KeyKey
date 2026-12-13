#pragma once

#include <Windows.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <stdexcept>
#include <string>
#include <vector>

namespace KeyKey::WindowsTsf::Arm64X {

inline constexpr const char* kExports[] = {
    "DllCanUnloadNow", "DllGetClassObject", "DllRegisterServer", "DllUnregisterServer",
    "KeyKeyQueryTsfState", "KeyKeyRestoreTsfState", "KeyKeyRegisterTsfState",
    "KeyKeyRegisterTsfStateForArm64", "KeyKeyRetireLegacyProfiles"
};

// Bound every read before interpreting the linker-produced PE. The router is
// data-only and small; reject unexpected formats rather than guessing at them.
class Image {
public:
    std::vector<std::uint8_t> bytes;
    std::size_t nt = 0, optional = 0;

    template<class T> T read(std::size_t at) const {
        if (at > bytes.size() || sizeof(T) > bytes.size() - at)
            throw std::runtime_error("Truncated ARM64X image");
        T result;
        std::memcpy(&result, bytes.data() + at, sizeof(result));
        return result;
    }
    void range(std::size_t at, std::size_t size) const {
        if (at > bytes.size() || size > bytes.size() - at)
            throw std::runtime_error("Invalid ARM64X RVA");
    }
    std::string string(std::size_t at) const {
        range(at, 1);
        const auto begin = bytes.begin() + at;
        const auto end = std::find(begin, bytes.begin() + (std::min)(bytes.size(), at + 256), 0);
        if (end == bytes.end() || end - begin >= 256 || *end != 0)
            throw std::runtime_error("Invalid ARM64X export string");
        return std::string(begin, end);
    }
    std::pair<DWORD, DWORD> directory(std::size_t index) const {
        const auto at = optional + 112 + index * 8;
        return {read<DWORD>(at), read<DWORD>(at + 4)};
    }
    std::map<std::string, std::string> exports() const {
        const auto [rva, size] = directory(IMAGE_DIRECTORY_ENTRY_EXPORT);
        range(rva, size);
        if (size < sizeof(IMAGE_EXPORT_DIRECTORY)) throw std::runtime_error("Missing export table");
        const auto table = read<IMAGE_EXPORT_DIRECTORY>(rva);
        if (table.NumberOfNames != std::size(kExports) || table.NumberOfFunctions != table.NumberOfNames)
            throw std::runtime_error("Unexpected ARM64X exports");
        std::map<std::string, std::string> result;
        for (DWORD i = 0; i < table.NumberOfNames; ++i) {
            const auto name = string(read<DWORD>(table.AddressOfNames + i * 4));
            const auto ordinal = read<WORD>(table.AddressOfNameOrdinals + i * 2);
            if (ordinal >= table.NumberOfFunctions) throw std::runtime_error("Invalid export ordinal");
            const auto target = read<DWORD>(table.AddressOfFunctions + ordinal * 4);
            if (target < rva || target - rva >= size) throw std::runtime_error("Router contains code export");
            if (!result.emplace(name, string(target)).second) throw std::runtime_error("Duplicated export");
        }
        return result;
    }
    void checkExports(const char* implementation) const {
        const auto found = exports();
        for (const auto* name : kExports) {
            const auto entry = found.find(name);
            if (entry == found.end() || entry->second != std::string(implementation) + "." + name)
                throw std::runtime_error("Unexpected ARM64X forwarding target");
        }
    }
};

inline Image Map(const std::vector<std::uint8_t>& file) {
    Image source{file};
    if (source.read<WORD>(0) != IMAGE_DOS_SIGNATURE) throw std::runtime_error("Missing MZ header");
    source.nt = source.read<DWORD>(0x3c);
    if (source.read<DWORD>(source.nt) != IMAGE_NT_SIGNATURE ||
        source.read<WORD>(source.nt + 4) != IMAGE_FILE_MACHINE_ARM64)
        throw std::runtime_error("Router must have ARM64 native view");
    source.optional = source.nt + 24;
    if (source.read<WORD>(source.nt + 20) < sizeof(IMAGE_OPTIONAL_HEADER64) ||
        source.read<WORD>(source.optional) != IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
        !(source.read<WORD>(source.nt + 22) & IMAGE_FILE_DLL) ||
        source.read<DWORD>(source.optional + 16) != 0 ||
        source.read<DWORD>(source.optional + 108) < IMAGE_NUMBEROF_DIRECTORY_ENTRIES)
        throw std::runtime_error("Router must be a data-only PE32+ DLL");
    const auto imageSize = source.read<DWORD>(source.optional + 56);
    const auto headerSize = source.read<DWORD>(source.optional + 60);
    if (!imageSize || imageSize > 16 * 1024 * 1024 || headerSize > imageSize)
        throw std::runtime_error("Invalid router image size");
    source.range(0, headerSize);
    Image image;
    image.nt = source.nt; image.optional = source.optional;
    image.bytes.resize(imageSize);
    std::copy_n(file.begin(), headerSize, image.bytes.begin());
    const auto sections = source.read<WORD>(source.nt + 6);
    if (!sections || sections > 96) throw std::runtime_error("Invalid router sections");
    const auto sectionStart = source.optional + source.read<WORD>(source.nt + 20);
    for (WORD i = 0; i < sections; ++i) {
        const auto section = source.read<IMAGE_SECTION_HEADER>(sectionStart + i * sizeof(IMAGE_SECTION_HEADER));
        source.range(section.PointerToRawData, section.SizeOfRawData);
        image.range(section.VirtualAddress, section.SizeOfRawData);
        std::copy_n(file.begin() + section.PointerToRawData, section.SizeOfRawData,
                    image.bytes.begin() + section.VirtualAddress);
    }
    return image;
}

inline void ApplyX64Fixups(Image& image) {
    const auto [config, configSize] = image.directory(IMAGE_DIRECTORY_ENTRY_LOAD_CONFIG);
    constexpr auto minimum = offsetof(IMAGE_LOAD_CONFIG_DIRECTORY64, DynamicValueRelocTableSection) + sizeof(WORD);
    image.range(config, minimum);
    if (!config || configSize < minimum || image.read<DWORD>(config) < minimum)
        throw std::runtime_error("Missing ARM64X load configuration");
    const auto relocationVa = image.read<std::uint64_t>(config + offsetof(IMAGE_LOAD_CONFIG_DIRECTORY64, DynamicValueRelocTable));
    std::size_t table;
    if (relocationVa) {
        const auto imageBase = image.read<std::uint64_t>(image.optional + 24);
        if (relocationVa < imageBase || relocationVa - imageBase > UINT32_MAX)
            throw std::runtime_error("Invalid dynamic relocation address");
        table = static_cast<std::size_t>(relocationVa - imageBase);
    } else {
        const auto sectionNumber = image.read<WORD>(config + offsetof(IMAGE_LOAD_CONFIG_DIRECTORY64, DynamicValueRelocTableSection));
        const auto offset = image.read<DWORD>(config + offsetof(IMAGE_LOAD_CONFIG_DIRECTORY64, DynamicValueRelocTableOffset));
        const auto sections = image.read<WORD>(image.nt + 6);
        if (!sectionNumber || sectionNumber > sections) throw std::runtime_error("Missing dynamic relocations");
        const auto sectionAt = image.optional + image.read<WORD>(image.nt + 20) +
            (sectionNumber - 1) * sizeof(IMAGE_SECTION_HEADER);
        const auto section = image.read<IMAGE_SECTION_HEADER>(sectionAt);
        if (section.SizeOfRawData < 8 || offset > section.SizeOfRawData - 8)
            throw std::runtime_error("Invalid dynamic relocation offset");
        table = static_cast<std::size_t>(section.VirtualAddress) + offset;
    }
    if (image.read<DWORD>(table) != 1) throw std::runtime_error("Unsupported dynamic relocation version");
    const auto size = image.read<DWORD>(table + 4);
    image.range(table + 8, size);
    const auto end = table + 8 + size;
    bool applied = false;
    for (auto at = table + 8; at < end;) {
        if (end - at < 12) throw std::runtime_error("Truncated dynamic relocation");
        const auto symbol = image.read<std::uint64_t>(at);
        const auto length = image.read<DWORD>(at + 8);
        at += 12;
        if (length > end - at || symbol != 6) throw std::runtime_error("Unexpected dynamic relocation");
        const auto recordEnd = at + length;
        for (auto block = at; block < recordEnd;) {
            if (recordEnd - block < 8) throw std::runtime_error("Truncated ARM64X block");
            const auto page = image.read<DWORD>(block);
            const auto blockSize = image.read<DWORD>(block + 4);
            if ((page & 0xfff) || blockSize < 8 || blockSize % 4 || blockSize > recordEnd - block)
                throw std::runtime_error("Invalid ARM64X block");
            const auto blockEnd = block + blockSize;
            for (auto entryAt = block + 8; entryAt < blockEnd;) {
                const auto entry = image.read<WORD>(entryAt); entryAt += 2;
                if (!entry) { if (entryAt != blockEnd) throw std::runtime_error("Invalid fixup padding"); break; }
                const auto kind = (entry >> 12) & 3;
                const auto argument = entry >> 14;
                const auto target = static_cast<std::size_t>(page) + (entry & 0xfff);
                const auto width = kind == 2 ? 4u : 1u << argument;
                image.range(target, width);
                if (kind == 0) std::fill_n(image.bytes.begin() + target, width, std::uint8_t{0});
                else if (kind == 1 && argument && width <= blockEnd - entryAt) {
                    std::array<std::uint8_t, 8> value{};
                    std::copy_n(image.bytes.begin() + entryAt, width, value.begin());
                    std::copy_n(value.begin(), width, image.bytes.begin() + target);
                    entryAt += width;
                } else if (kind == 2 && blockEnd - entryAt >= 2) {
                    const auto magnitude = image.read<WORD>(entryAt) * ((argument & 2) ? 8u : 4u);
                    const auto value = image.read<DWORD>(target) + ((argument & 1) ? 0u - magnitude : magnitude);
                    std::memcpy(image.bytes.data() + target, &value, sizeof(value));
                    entryAt += 2;
                } else throw std::runtime_error("Unsupported ARM64X fixup");
                applied = true;
            }
            block = blockEnd;
        }
        at = recordEnd;
    }
    if (!applied) throw std::runtime_error("Router has no ARM64X fixups");
}

inline void Verify(const std::vector<std::uint8_t>& file) {
    auto image = Map(file);
    image.checkExports("KeyKeyTsf_arm64");
    ApplyX64Fixups(image);
    if (image.read<WORD>(image.nt + 4) != IMAGE_FILE_MACHINE_AMD64)
        throw std::runtime_error("Missing x64 view");
    image.checkExports("KeyKeyTsf_x64");
}

inline std::vector<std::uint8_t> Read(const std::filesystem::path& path) {
    std::ifstream input(path, std::ios::binary | std::ios::ate);
    if (!input || input.tellg() <= 0 || input.tellg() > 4 * 1024 * 1024)
        throw std::runtime_error("Invalid router file size");
    std::vector<std::uint8_t> file(static_cast<std::size_t>(input.tellg()));
    input.seekg(0); input.read(reinterpret_cast<char*>(file.data()), file.size());
    if (!input) throw std::runtime_error("Cannot read router");
    return file;
}

} // namespace KeyKey::WindowsTsf::Arm64X
