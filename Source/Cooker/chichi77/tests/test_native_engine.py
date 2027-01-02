"""Native preparation boundaries and receipt verification, without a compiler fixture."""
import hashlib,json,os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import nullcontext
from keykey_model.native_engine import cached_engine,identity_key,prepare,verify_engine,source_identity
from keykey_model.logging import RunLog

class Log:
    def path(self,*a):pass
    def emit(self,*a):pass
    def writable_scope(self,*a):return nullcontext()

class NativePreparationTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.output=self.root/"Installer/local-builds/run"
        self.output.mkdir(parents=True)
        self.identity={"sources":{"Cargo.lock":"locked"},"toolchain":"1.99.1","features":[],"host":"fixture-host","example":"typing-cost"}
        self.env=SimpleNamespace(repo=self.root,output=self.output,engine=None,log=Log(),
            config={"validation":{},"native_engine":{"crate":str(self.root/"crate"),
            "cache_root":str(self.root/"Installer/local-builds/native"),"features":[]}})
        self.env.path=lambda p:Path(p).resolve()
        self.env.write_json=lambda p,v:(self.output/p).write_text(json.dumps(v))
        self.calls=[]
    def binary(self,p):
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b"native fixture");p.chmod(0o755)
        return p
    def build(self,env,args,**kwargs):
        self.calls.append(args)
        if kwargs.get("stream"):
            target=Path(kwargs["environ"]["CARGO_TARGET_DIR"])
            self.binary(target/"fixture-host/release/examples"/("typing-cost.exe" if os.name=="nt" else "typing-cost"))
        return ""
    def patches(self):
        from contextlib import ExitStack
        stack=ExitStack()
        stack.enter_context(patch("keykey_model.native_engine.build_identity",return_value=(self.root/"crate",self.identity,{"cargo":Path("cargo"),"rustc":Path("rustc")})))
        stack.enter_context(patch("keykey_model.native_engine.source_identity",return_value={"sources":self.identity["sources"]}))
        stack.enter_context(patch("keykey_model.native_engine.run_command",side_effect=self.build))
        return stack
    def test_check_plans_missing_binary_without_compiling_or_creating_cache(self):
        with self.patches():r=prepare(self.env,check_only=True)
        self.assertEqual(r["status"],"build-required");self.assertEqual(self.calls,[])
        self.assertFalse((self.root/"Installer/local-builds/native").exists())
        self.assertIsNone(self.env.engine)
    def test_build_receipt_and_cache_hit_avoid_second_compilation(self):
        with self.patches():first=prepare(self.env)
        self.assertEqual(first["status"],"built");self.assertEqual(len(self.calls),1)
        self.env.engine=None
        with self.patches():second=prepare(self.env)
        self.assertEqual(second["status"],"cache-hit");self.assertEqual(len(self.calls),1)
        self.assertEqual(first["binary_sha256"],second["binary_sha256"])
    def test_binary_tampering_fails_instead_of_silently_rebuilding(self):
        with self.patches():first=prepare(self.env)
        Path(first["binary"]).write_bytes(b"tampered");self.env.engine=None
        with self.patches(),self.assertRaisesRegex(ValueError,"executable changed"):prepare(self.env)
        self.assertEqual(len(self.calls),1)
    def test_changed_source_and_shared_header_change_actual_build_identity(self):
        crate=self.root/"crate";(crate/"src").mkdir(parents=True);(crate/"examples").mkdir()
        shared=self.root/"Shared";shared.mkdir()
        for f in ("Cargo.toml","Cargo.lock","build.rs","src/lib.rs","examples/typing-cost.rs"):
            (crate/f).write_text("fixture")
        (crate/"rust-toolchain.toml").write_text('[toolchain]\nchannel="1.99.1"\n')
        for f in ("CangjieRankingData.h","CangjieUnicodeData.h"):(shared/f).write_text("original")
        first=source_identity(crate,Log())
        (shared/"CangjieRankingData.h").write_text("changed")
        second=source_identity(crate,Log())
        self.assertNotEqual(identity_key(first),identity_key(second))
        self.assertNotEqual(first["sources"]["../Shared/CangjieRankingData.h"],second["sources"]["../Shared/CangjieRankingData.h"])
    def test_failed_build_does_not_publish_receipt(self):
        with self.patches(),patch("keykey_model.native_engine.run_command",side_effect=ValueError("compiler failed")):
            with self.assertRaisesRegex(ValueError,"compiler failed"):prepare(self.env)
        self.assertEqual(list((self.root/"Installer/local-builds/native").rglob("receipt.json")),[])
        self.assertFalse((self.root/"Installer/local-builds/native/.build-lock").exists())
    def test_explicit_engine_requires_hash_and_rejects_wrong_hash(self):
        self.env.engine=self.binary(self.root/"external")
        with self.assertRaisesRegex(ValueError,"requires validation.engine_sha256"):verify_engine(self.env)
        self.env.config["validation"]["engine_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"Unexpected Rust"):verify_engine(self.env)
        self.env.config["validation"]["engine_sha256"]=hashlib.sha256(self.env.engine.read_bytes()).hexdigest()
        self.assertEqual(prepare(self.env)["status"],"external-verified")
    def test_receipt_cannot_point_outside_its_cache(self):
        entry=self.root/"entry";entry.mkdir();binary=self.binary(self.root/"outside")
        (entry/"receipt.json").write_text(json.dumps({"format":1,"identity":self.identity,
            "identity_sha256":identity_key(self.identity),"binary":"../outside","binary_sha256":hashlib.sha256(binary.read_bytes()).hexdigest()}))
        with self.assertRaisesRegex(ValueError,"escapes cache"):cached_engine(entry,self.identity,Log())
    def test_cache_write_scope_keeps_default_output_and_rejects_other_paths(self):
        folder=self.output/"log-test";folder.mkdir();log=RunLog(folder)
        try:
            with log.writable_scope(self.root/"cache"):log.path("WRITE",self.root/"cache/file")
            log.path("WRITE",folder/"own")
            with self.assertRaises(PermissionError):log.path("WRITE",self.root/"cache/file2")
        finally:log.finish("test",{})
