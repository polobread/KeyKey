"""Build and verify the native evaluator; model construction remains Python (MIT)."""
from contextlib import contextmanager
from pathlib import Path
import hashlib,json,os,platform,queue,shutil,subprocess,threading,time,tomllib
from .logging import digest

SOURCE_GLOBS=("Cargo.toml","Cargo.lock","rust-toolchain.toml","build.rs",
              "src/**/*.rs","examples/**/*.rs",
              "../Shared/CangjieRankingData.h","../Shared/CangjieUnicodeData.h")


def run_command(env,args,*,cwd=None,environ=None,stream=False):
    args=[str(a) for a in args]
    env.log.emit("NATIVE COMMAND "+json.dumps(args))
    if not stream:
        result=subprocess.run(args,cwd=cwd,env=environ,capture_output=True,text=True)
        if result.returncode:
            raise ValueError("Native prerequisite failed: "+result.stderr.strip()+"; command="+json.dumps(args))
        return result.stdout.strip()
    events=queue.Queue()
    process=subprocess.Popen(args,cwd=cwd,env=environ,stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace")
    def read():
        try:
            for line in process.stdout:events.put(line.rstrip())
        finally:
            process.stdout.close();events.put(None)
    thread=threading.Thread(target=read,daemon=True);thread.start()
    started=time.monotonic()
    while True:
        try:line=events.get(timeout=20)
        except queue.Empty:
            env.log.emit(f"NATIVE BUILD running {time.monotonic()-started:.0f}s");continue
        if line is None:break
        env.log.emit("CARGO "+line)
    code=process.wait();thread.join()
    if code:raise ValueError(f"Native build failed (exit {code}); see run.log")
    return ""


def source_identity(crate,log):
    crate=Path(crate).resolve();sources={}
    for pattern in SOURCE_GLOBS:
        files=sorted(crate.glob(pattern))
        if not files:raise ValueError("Missing native source: "+str(crate/pattern))
        for path in files:
            path=path.resolve();log.path("READ",path)
            sources[os.path.relpath(path,crate).replace(os.sep,"/")]=digest(path)
    # Cargo configuration also affects compilation. Do not inherit an undeclared
    # ancestor config; CARGO_HOME is separately isolated for each cache.
    for parent in (crate,*crate.parents):
        for filename in ("config","config.toml"):
            config=parent/".cargo"/filename
            if config.is_file():raise ValueError("Undeclared Cargo configuration: "+str(config))
    toolchain=tomllib.loads((crate/"rust-toolchain.toml").read_text())["toolchain"]["channel"]
    return {"sources":dict(sorted(sources.items())),"toolchain":toolchain}


def build_identity(env,spec):
    crate=env.path(spec["crate"])
    identity=source_identity(crate,env.log)
    features=spec.get("features",[])
    if not isinstance(features,list) or any(not isinstance(f,str) or not f or
        any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_/-" for c in f) for f in features):
        raise ValueError("native_engine.features must be a list of Cargo feature names")
    rustup=shutil.which("rustup")
    if not rustup:raise ValueError("Install rustup and the toolchain in Source/Guanyinma/rust-toolchain.toml first")
    rustup=Path(rustup).absolute()
    # 'which' never installs a toolchain; use the actual installed binaries,
    # not rustup shims which may automatically install during Cargo execution.
    binaries={}
    for name in ("cargo","rustc"):
        path=Path(run_command(env,[rustup,"which","--toolchain",identity["toolchain"],name])).resolve(strict=True)
        env.log.path("READ",path);binaries[name]=path
    rustc=run_command(env,[binaries["rustc"],"-vV"])
    host=next((s.removeprefix("host: ") for s in rustc.splitlines() if s.startswith("host: ")),None)
    if not host:raise ValueError("rustc -vV did not report a host target")
    identity.update(builder_sha256=digest(Path(__file__)),rustc=rustc,cargo=run_command(env,[binaries["cargo"],"-V"]),
                    host=host,features=features,profile="release",example=spec.get("example","typing-cost"),
                    rustc_sha256=digest(binaries["rustc"]),cargo_sha256=digest(binaries["cargo"]),
                    platform=platform.platform())
    return crate,identity,binaries


def identity_key(identity):
    return hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def cached_engine(entry,identity,log):
    receipt=entry/"receipt.json"
    if not receipt.is_file():return None
    log.path("READ",receipt);data=json.loads(receipt.read_text())
    if data.get("format")!=1 or data.get("identity")!=identity or data.get("identity_sha256")!=identity_key(identity):
        raise ValueError("Native cache receipt identity changed: "+str(receipt))
    binary=(entry/data["binary"]).resolve()
    if not binary.is_relative_to(entry.resolve()) or not binary.is_file() or not os.access(binary,os.X_OK):
        raise ValueError("Native cache executable is missing or escapes cache: "+str(binary))
    log.path("READ",binary)
    if digest(binary)!=data.get("binary_sha256"):raise ValueError("Native cache executable changed: "+str(binary))
    return binary,receipt,data


@contextmanager
def cache_lock(root,log):
    lock=root/".build-lock"
    start=time.monotonic()
    while True:
        try:lock.mkdir();break
        except FileExistsError:
            if time.monotonic()-start>600:
                raise ValueError("Native cache is locked; inspect running builds before removing "+str(lock))
            log.emit("WAIT native cache lock "+str(lock));time.sleep(5)
    try:yield
    finally:lock.rmdir()


def verify_engine(env):
    if env.engine is None or not env.engine.is_file():raise ValueError("Missing native replay engine")
    env.log.path("READ",env.engine)
    if not os.access(env.engine,os.X_OK):raise ValueError("Replay engine is not executable: "+str(env.engine))
    actual=digest(env.engine)
    expected=getattr(env,"native_engine_sha256",None) or env.config["validation"].get("engine_sha256")
    if not expected:raise ValueError("Explicit engine requires validation.engine_sha256 in the config")
    if actual!=expected:raise ValueError("Unexpected Rust replay engine hash")
    return actual


def prepare(env,check_only=False):
    if env.engine is not None:
        value=verify_engine(env)
        result={"status":"external-verified","binary":str(env.engine),"binary_sha256":value}
        env.native_engine_info=result
        if not check_only:env.write_json("native-engine.json",result)
        return result
    spec=env.config.get("native_engine")
    if not spec:raise ValueError("Missing native replay engine; configure native_engine or runtime.engine/--engine with its SHA")
    crate,identity,binaries=build_identity(env,spec)
    root=env.path(spec["cache_root"]);allowed=(env.repo/"Installer/local-builds").resolve()
    if root==allowed or not root.is_relative_to(allowed):raise ValueError("Native cache must be under Installer/local-builds")
    entry=root/identity_key(identity)
    hit=cached_engine(entry,identity,env.log)
    status="cache-hit" if hit else "build-required"
    if not hit and not check_only:
        with env.log.writable_scope(root):
            root.mkdir(parents=True,exist_ok=True)
            with cache_lock(root,env.log):
                hit=cached_engine(entry,identity,env.log)
                if hit:status="cache-hit"
                else:
                    entry.mkdir(parents=True,exist_ok=True)
                    target=entry/"target";home=root/"cargo-home";temporary=entry/"tmp"
                    home.mkdir(exist_ok=True);temporary.mkdir(exist_ok=True)
                    # Avoid global Cargo caches/config and inherited compiler flags.
                    clean={k:v for k,v in os.environ.items() if not
                           k.startswith(("CARGO_","RUSTFLAGS","RUSTDOCFLAGS","RUSTC_"))}
                    clean.update(CARGO_HOME=str(home),CARGO_TARGET_DIR=str(target),
                        RUSTC=str(binaries["rustc"]),RUSTUP_TOOLCHAIN=identity["toolchain"],
                        CARGO_INCREMENTAL="0",RUSTFLAGS="",CARGO_ENCODED_RUSTFLAGS="",
                        TMPDIR=str(temporary),TMP=str(temporary),TEMP=str(temporary))
                    args=[binaries["cargo"],"build","--locked","--release","--example",identity["example"],
                          "--target",identity["host"],"--manifest-path",crate/"Cargo.toml"]
                    if spec.get("offline"):args += ["--offline"]
                    if identity["features"]:args+=["--features",",".join(identity["features"])]
                    # Build.rs reads the registered shared Cangjie headers. Cargo
                    # registry downloads and compiler writes are confined to cache.
                    run_command(env,args,cwd=entry,environ=clean,stream=True)
                    if source_identity(crate,env.log)["sources"]!=identity["sources"]:
                        raise ValueError("Native source changed during compilation")
                    binary=target/identity["host"]/"release/examples"/(identity["example"]+(".exe" if os.name=="nt" else ""))
                    if not binary.is_file():raise ValueError("Cargo did not produce "+str(binary))
                    data={"format":1,"identity":identity,"identity_sha256":identity_key(identity),
                          "binary":str(binary.relative_to(entry)),"binary_sha256":digest(binary)}
                    (entry/"receipt.json").write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
                    generated=sorted(p for folder in (entry,home) for p in folder.rglob("*") if p.is_file())
                    for path in generated:env.log.path("CREATE",path)
                    env.log.emit(f"NATIVE generated files: {len(generated)}")
                    hit=cached_engine(entry,identity,env.log);status="built"
    result={"status":status,"identity_sha256":identity_key(identity),"identity":identity,"cache":str(entry)}
    if hit:
        env.engine,receipt,data=hit;env.native_engine_sha256=data["binary_sha256"]
        result.update(binary=str(env.engine),binary_sha256=data["binary_sha256"],receipt=str(receipt))
        verify_engine(env)
    if not check_only:env.write_json("native-engine.json",result)
    env.native_engine_info=result
    env.log.emit("NATIVE "+status+" "+str(entry))
    return result
