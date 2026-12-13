"""Non-loading PE/ARM64X validation, matching Deployment/PortableExecutable.cs."""
import struct

ROUTER_EXPORTS = {
    "DllCanUnloadNow", "DllGetClassObject", "DllRegisterServer", "DllUnregisterServer",
    "KeyKeyQueryTsfState", "KeyKeyRestoreTsfState", "KeyKeyRegisterTsfState",
    "KeyKeyRetireLegacyProfiles", "KeyKeyRegisterTsfStateForArm64",
}


def verify(data, machine, arm64x=False):
    def number(fmt, offset):
        size = struct.calcsize(fmt)
        assert 0 <= offset <= len(data) - size, "truncated PE structure"
        return struct.unpack_from(fmt, data, offset)[0]

    assert number("<H", 0) == 0x5A4D, "invalid DOS header"
    nt = number("<I", 0x3C)
    assert nt >= 64, "invalid PE header offset"
    assert number("<I", nt) == 0x4550, "invalid PE signature"
    assert number("<H", nt + 4) == machine, "incorrect PE architecture"
    if not arm64x:
        return
    optional = nt + 24
    assert machine == 0xAA64 and number("<H", optional) == 0x20B
    assert number("<H", nt + 22) & 0x2000, "router must be a DLL"
    assert number("<I", optional + 16) == 0, "router must be data-only"
    assert number("<I", optional + 108) >= 16
    section_count = number("<H", nt + 6)
    assert 0 < section_count <= 96
    sections = optional + number("<H", nt + 20)
    image_size = number("<I", optional + 56)
    headers = number("<I", optional + 60)
    assert 0 < image_size <= 16 * 1024**2 and headers <= min(len(data), image_size)
    mapped = bytearray(image_size)
    mapped[:headers] = data[:headers]
    for i in range(section_count):
        section = sections + i * 40
        address = number("<I", section + 12)
        length = number("<I", section + 16)
        offset = number("<I", section + 20)
        assert headers <= address <= image_size - length
        assert offset <= len(data) - length
        mapped[address:address + length] = data[offset:offset + length]
    data = mapped

    def bounds(offset, length):
        assert 0 <= offset <= len(data) - length, "invalid ARM64X RVA"

    def string(offset):
        bounds(offset, 1)
        end = data.find(b"\0", offset, min(len(data), offset + 256))
        assert end >= offset, "invalid export string"
        return data[offset:end].decode("ascii")

    def exports(implementation):
        rva = number("<I", optional + 112)
        size = number("<I", optional + 116)
        assert size >= 40
        bounds(rva, size)
        functions, names, function_rva, name_rva, ordinal_rva = struct.unpack_from("<5I", data, rva + 20)
        assert functions == names == len(ROUTER_EXPORTS), "incorrect router exports"
        seen = set()
        for i in range(names):
            name = string(number("<I", name_rva + i * 4))
            assert name in ROUTER_EXPORTS and name not in seen
            seen.add(name)
            ordinal = number("<H", ordinal_rva + i * 2)
            assert ordinal < functions
            target = number("<I", function_rva + ordinal * 4)
            assert rva <= target < rva + size, "router contains code export"
            assert string(target) == implementation + "." + name, "wrong router forwarding target"

    exports("KeyKeyTsf_arm64")
    config = number("<I", optional + 112 + 10 * 8)
    config_size = number("<I", optional + 116 + 10 * 8)
    assert config != 0 and config_size >= 232 and number("<I", config) >= 232
    bounds(config, 232)
    relocation_va = number("<Q", config + 192)
    if relocation_va:
        base = number("<Q", optional + 24)
        assert base <= relocation_va <= base + 0xFFFFFFFF
        table = relocation_va - base
    else:
        section = number("<H", config + 228)
        assert 1 <= section <= section_count
        section_at = sections + (section - 1) * 40
        offset = number("<I", config + 224)
        assert offset <= number("<I", section_at + 16) - 8
        table = number("<I", section_at + 12) + offset
    assert number("<I", table) == 1, "unsupported dynamic relocation version"
    size = number("<I", table + 4)
    bounds(table + 8, size)
    end = table + 8 + size
    cursor, applied = table + 8, False
    while cursor < end:
        assert end - cursor >= 12
        symbol = number("<Q", cursor)
        length = number("<I", cursor + 8)
        assert symbol == 6 and 0 < length <= end - cursor - 12, "invalid ARM64X relocation record"
        record_end = cursor + 12 + length
        block = cursor + 12
        while block < record_end:
            assert record_end - block >= 8
            page = number("<I", block)
            block_size = number("<I", block + 4)
            assert page % 4096 == 0 and 8 <= block_size <= record_end - block and block_size % 4 == 0
            block_end, entry_at = block + block_size, block + 8
            while entry_at < block_end:
                entry = number("<H", entry_at)
                entry_at += 2
                if entry == 0:
                    assert entry_at == block_end, "invalid ARM64X padding"
                    break
                kind, argument = (entry >> 12) & 3, entry >> 14
                width = 4 if kind == 2 else 1 << argument
                target = page + (entry & 0xFFF)
                bounds(target, width)
                if kind == 0:
                    data[target:target + width] = bytes(width)
                elif kind == 1 and argument and width <= block_end - entry_at:
                    value = data[entry_at:entry_at + width]
                    data[target:target + width] = value
                    entry_at += width
                elif kind == 2 and block_end - entry_at >= 2:
                    magnitude = number("<H", entry_at) * (8 if argument & 2 else 4)
                    value = (number("<I", target) + (-magnitude if argument & 1 else magnitude)) & 0xFFFFFFFF
                    struct.pack_into("<I", data, target, value)
                    entry_at += 2
                else:
                    raise AssertionError("unsupported ARM64X fixup")
                applied = True
            block = block_end
        cursor = record_end
    assert applied and number("<H", nt + 4) == 0x8664, "missing ARM64X x64 view"
    exports("KeyKeyTsf_x64")
