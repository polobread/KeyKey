"""Native target execution must not require a cross-target runner or share reports."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

DIRECTORY = Path(__file__).parent
sys.path.insert(0, str(DIRECTORY))
SPEC = importlib.util.spec_from_file_location("guanyinma_run_ci", DIRECTORY / "run-ci.py")
RUN_CI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RUN_CI)


class NativeTargetTests(unittest.TestCase):
    def test_explicit_native_arm64_target_runs_without_cross_runner_and_has_own_report(self):
        values = {"target": "aarch64-pc-windows-msvc", "cc_json": '["cl.exe"]'}
        with mock.patch.object(sys, "argv", ["run-ci.py", "--platform", "windows", "--sqlite-provider", "bundled",
                                             "--windows-target", values["target"], "--report-id", "windows-arm64", "--smoke"]), \
             mock.patch.object(RUN_CI.configure, "native") as native, \
             mock.patch.dict(RUN_CI.configure.OUTPUT_VALUES, values, clear=True), \
             mock.patch.object(RUN_CI.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)) as run:
            self.assertEqual(RUN_CI.main(), 0)
            self.assertEqual(native.call_args.args[0].windows_target, values["target"])
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--target") + 1], values["target"])
            self.assertNotIn("--runner-json", command)
            self.assertEqual(command[command.index("--smoke-platform") + 1], "windows")
            self.assertEqual(Path(command[command.index("--report") + 1]).parent.name, "windows-arm64")

    def test_report_id_cannot_escape_artifact_directory(self):
        with mock.patch.object(sys, "argv", ["run-ci.py", "--platform", "windows", "--sqlite-provider", "bundled",
                                             "--report-id", "../../elsewhere"]), \
             mock.patch.object(RUN_CI.configure, "native") as native:
            with self.assertRaises(SystemExit):
                RUN_CI.main()
            native.assert_not_called()


if __name__ == "__main__":
    unittest.main()
