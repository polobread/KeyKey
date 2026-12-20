#include <cstddef>
#include <dlfcn.h>

struct dl_phdr_info;
using ProgramHeaderCallback = int (*)(dl_phdr_info*, std::size_t, void*);

extern "C" int __wrap_dl_iterate_phdr(ProgramHeaderCallback callback, void* data) {
    using Iterate = int (*)(ProgramHeaderCallback, void*);
    static const auto iterate = reinterpret_cast<Iterate>(dlsym(RTLD_DEFAULT, "dl_iterate_phdr"));
    return iterate ? iterate(callback, data) : 0;
}
