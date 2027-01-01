"""Explicit libm choice for reproducible model-time powers (no Rust dependency)."""
import ctypes,math

def power10(backend):
    if backend=='pow':return lambda value:10.0**value,'Python pow'
    if backend!='exp10':raise ValueError('Unknown math backend: '+backend)
    # The reviewed Rust executable used LLVM's constant-base pow lowering to
    # libm exp10. Calling the same system math operation avoids last-bit score
    # differences; all model construction remains in Python.
    library=ctypes.CDLL(None)
    for name in ('__exp10','exp10'):
        try:function=getattr(library,name)
        except AttributeError:continue
        function.argtypes=[ctypes.c_double];function.restype=ctypes.c_double
        return function,'system libm '+name
    raise ValueError('This platform has no exp10; select the explicit pow backend and validate it as a new numeric profile')
