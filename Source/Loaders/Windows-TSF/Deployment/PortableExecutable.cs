// Kept compatible with Windows PowerShell's Add-Type compiler so packaging and
// installation validate the same PE roles without loading an untrusted DLL.
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace KeyKey.Deployment
{
    public static class PortableExecutable
    {
        public static readonly string[] RouterExports = {
            "DllCanUnloadNow", "DllGetClassObject", "DllRegisterServer", "DllUnregisterServer",
            "KeyKeyQueryTsfState", "KeyKeyRestoreTsfState", "KeyKeyRegisterTsfState",
            "KeyKeyRetireLegacyProfiles", "KeyKeyRegisterTsfStateForArm64"
        };

        public static void Verify(string path, ushort expectedMachine, bool arm64x)
        {
            VerifyBytes(File.ReadAllBytes(path), expectedMachine, arm64x);
        }

        public static void VerifyBytes(byte[] data, ushort expectedMachine, bool arm64x)
        {
            var pe = new Image(data);
            if (pe.Machine != expectedMachine) throw new InvalidDataException("Incorrect PE architecture.");
            if (arm64x) pe.VerifyRouter();
        }

        private sealed class Image
        {
            private byte[] data;
            private readonly int header;
            private readonly int optional;
            private readonly int sections;
            private readonly int sectionCount;
            public readonly ushort Machine;
            public Image(byte[] bytes)
            {
                data = bytes;
                if (U16(0) != 0x5a4d) throw new InvalidDataException("Invalid PE DOS header.");
                header = checked((int)U32(0x3c));
                if (header < 64) throw new InvalidDataException("Invalid PE header offset.");
                if (U32(header) != 0x4550) throw new InvalidDataException("Invalid PE signature.");
                Machine = U16(header + 4);
                sectionCount = U16(header + 6);
                optional = header + 24;
                sections = checked(optional + U16(header + 20));
            }
            private void Bounds(int offset, int count)
            {
                if (offset < 0 || count < 0 || offset > data.Length - count)
                    throw new InvalidDataException("Truncated PE structure.");
            }
            private ushort U16(int offset) { Bounds(offset, 2); return BitConverter.ToUInt16(data, offset); }
            private uint U32(int offset) { Bounds(offset, 4); return BitConverter.ToUInt32(data, offset); }
            private ulong U64(int offset) { Bounds(offset, 8); return BitConverter.ToUInt64(data, offset); }
            private int Rva(uint address, int length)
            {
                int offset = checked((int)address);
                Bounds(offset, length);
                return offset;
            }
            private string CString(int offset)
            {
                Bounds(offset, 1);
                int end = offset;
                while (end < data.Length && end - offset < 256 && data[end] != 0) end++;
                if (end == data.Length || end - offset == 256) throw new InvalidDataException("Invalid PE export string.");
                return Encoding.ASCII.GetString(data, offset, end - offset);
            }
            private void Map()
            {
                int size = checked((int)U32(optional + 56)), headers = checked((int)U32(optional + 60));
                if (size <= 0 || size > 16 * 1024 * 1024 || headers > size)
                    throw new InvalidDataException("Invalid ARM64X image size.");
                Bounds(0, headers);
                var mapped = new byte[size];
                Array.Copy(data, mapped, headers);
                for (int i = 0; i < sectionCount; i++) {
                    int section = checked(sections + i * 40);
                    int address = checked((int)U32(section + 12));
                    int length = checked((int)U32(section + 16));
                    int offset = checked((int)U32(section + 20));
                    Bounds(offset, length);
                    if (address < headers || address > size - length)
                        throw new InvalidDataException("Invalid ARM64X section.");
                    Array.Copy(data, offset, mapped, address, length);
                }
                data = mapped;
            }
            private void CheckExports(string implementation)
            {
                uint exportRva = U32(optional + 112), exportSize = U32(optional + 116);
                if (exportSize < 40) throw new InvalidDataException("Missing ARM64X exports.");
                int exports = Rva(exportRva, checked((int)exportSize));
                uint functions = U32(exports + 20), names = U32(exports + 24);
                if (functions != RouterExports.Length || names != RouterExports.Length)
                    throw new InvalidDataException("Unexpected ARM64X router export inventory.");
                int functionTable = Rva(U32(exports + 28), checked((int)functions * 4));
                int nameTable = Rva(U32(exports + 32), checked((int)names * 4));
                int ordinalTable = Rva(U32(exports + 36), checked((int)names * 2));
                var seen = new HashSet<string>(StringComparer.Ordinal);
                for (int i = 0; i < names; i++) {
                    string name = CString(Rva(U32(nameTable + i * 4), 1));
                    if (Array.IndexOf(RouterExports, name) < 0 || !seen.Add(name))
                        throw new InvalidDataException("Unexpected ARM64X router export.");
                    int ordinal = U16(ordinalTable + i * 2);
                    if (ordinal >= functions) throw new InvalidDataException("Invalid ARM64X export ordinal.");
                    uint target = U32(functionTable + ordinal * 4);
                    if (target < exportRva || (ulong)target >= (ulong)exportRva + exportSize ||
                        CString(Rva(target, 1)) != implementation + "." + name)
                        throw new InvalidDataException("ARM64X export must forward to the packaged implementations.");
                }
            }
            public void VerifyRouter()
            {
                if (Machine != 0xaa64 || U16(optional) != 0x20b || sectionCount == 0 || sectionCount > 96 ||
                    (U16(header + 22) & 0x2000) == 0 || U32(optional + 16) != 0 || U32(optional + 108) < 16)
                    throw new InvalidDataException("The ARM64X router must be a data-only ARM64 PE32+ DLL.");
                Map();
                CheckExports("KeyKeyTsf_arm64");
                uint configRva = U32(optional + 112 + 10 * 8), configSize = U32(optional + 116 + 10 * 8);
                if (configRva == 0 || configSize < 232) throw new InvalidDataException("Missing ARM64X dynamic relocation metadata.");
                int config = Rva(configRva, 232);
                if (U32(config) < 232) throw new InvalidDataException("Truncated ARM64X load configuration.");
                int relocations;
                ulong relocationVa = U64(config + 192);
                if (relocationVa != 0) {
                    ulong imageBase = U64(optional + 24);
                    if (relocationVa < imageBase || relocationVa - imageBase > uint.MaxValue)
                        throw new InvalidDataException("Invalid ARM64X relocation address.");
                    relocations = Rva((uint)(relocationVa - imageBase), 8);
                } else {
                    int section = U16(config + 228);
                    if (section < 1 || section > sectionCount) throw new InvalidDataException("Missing ARM64X relocation section.");
                    int sectionHeader = checked(sections + (section - 1) * 40);
                    uint displacement = U32(config + 224);
                    if (displacement > U32(sectionHeader + 16) - Math.Min(U32(sectionHeader + 16), 8u))
                        throw new InvalidDataException("Invalid ARM64X relocation offset.");
                    relocations = checked((int)(U32(sectionHeader + 12) + displacement));
                }
                if (U32(relocations) != 1) throw new InvalidDataException("Unsupported ARM64X dynamic relocation version.");
                int size = checked((int)U32(relocations + 4));
                Bounds(relocations + 8, size);
                int end = checked(relocations + 8 + size), cursor = relocations + 8;
                bool applied = false;
                while (cursor < end) {
                    if (end - cursor < 12) throw new InvalidDataException("Truncated ARM64X dynamic relocation record.");
                    ulong symbol = U64(cursor);
                    int payload = checked((int)U32(cursor + 8));
                    if (payload <= 0 || payload > end - cursor - 12)
                        throw new InvalidDataException("Invalid ARM64X dynamic relocation size.");
                    if (symbol != 6) throw new InvalidDataException("Unexpected dynamic relocation symbol.");
                    int recordEnd = checked(cursor + 12 + payload);
                    int block = cursor + 12;
                    while (block < recordEnd) {
                        if (recordEnd - block < 8) throw new InvalidDataException("Truncated ARM64X block.");
                        uint page = U32(block);
                        int blockSize = checked((int)U32(block + 4));
                        if ((page & 0xfff) != 0 || blockSize < 8 || blockSize % 4 != 0 || blockSize > recordEnd - block)
                            throw new InvalidDataException("Invalid ARM64X block.");
                        int blockEnd = block + blockSize, entryAt = block + 8;
                        while (entryAt < blockEnd) {
                            ushort entry = U16(entryAt); entryAt += 2;
                            if (entry == 0) {
                                if (entryAt != blockEnd) throw new InvalidDataException("Invalid ARM64X padding.");
                                break;
                            }
                            int kind = (entry >> 12) & 3, argument = entry >> 14;
                            int width = kind == 2 ? 4 : 1 << argument;
                            int target = Rva(checked(page + (uint)(entry & 0xfff)), width);
                            if (kind == 0) Array.Clear(data, target, width);
                            else if (kind == 1 && argument != 0 && width <= blockEnd - entryAt) {
                                var value = new byte[width];
                                Array.Copy(data, entryAt, value, 0, width);
                                Array.Copy(value, 0, data, target, width);
                                entryAt += width;
                            } else if (kind == 2 && blockEnd - entryAt >= 2) {
                                uint magnitude = (uint)U16(entryAt) * ((argument & 2) != 0 ? 8u : 4u);
                                uint value = unchecked(U32(target) + ((argument & 1) != 0 ? 0u - magnitude : magnitude));
                                Array.Copy(BitConverter.GetBytes(value), 0, data, target, 4);
                                entryAt += 2;
                            } else throw new InvalidDataException("Unsupported ARM64X fixup.");
                            applied = true;
                        }
                        block = blockEnd;
                    }
                    cursor = recordEnd;
                }
                if (!applied || U16(header + 4) != 0x8664)
                    throw new InvalidDataException("An ordinary ARM64 DLL is not an ARM64X router.");
                CheckExports("KeyKeyTsf_x64");
            }
        }
    }
}
