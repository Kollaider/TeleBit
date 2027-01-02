import importlib.util
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("build_dist", ROOT / "scripts" / "build_dist.py")
assert SPEC and SPEC.loader
build_dist = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_dist)


class UpdatePackagingTests(unittest.TestCase):
    def test_zip_skips_data_folder(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "TeleBit"
            source.mkdir()
            (source / "TeleBit.exe").write_text("exe", encoding="utf-8")
            (source / "update.bat").write_text("bat", encoding="utf-8")
            data = source / "data"
            data.mkdir()
            (data / "telebit.db").write_text("db", encoding="utf-8")
            zip_path = root / "TeleBit.zip"
            build_dist.make_zip(source, zip_path)
            with zipfile.ZipFile(zip_path) as archive:
                names = archive.namelist()
            self.assertIn("TeleBit/TeleBit.exe", names)
            self.assertIn("TeleBit/update.bat", names)
            self.assertFalse(any(name.startswith("TeleBit/data/") for name in names))

    def test_program_items_exclude_data(self) -> None:
        self.assertNotIn("data", build_dist.PROGRAM_ITEMS)

    def test_update_script_keeps_user_data(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            source = root / "update"
            target = root / "live"
            source.mkdir()
            target.mkdir()
            (source / "TeleBit.exe").write_text("new-exe", encoding="utf-8")
            (source / "README.txt").write_text("new-readme", encoding="utf-8")
            (source / "ui").mkdir()
            (source / "ui" / "index.html").write_text("new-ui", encoding="utf-8")
            (source / "update.ps1").write_text((ROOT / "packaging" / "update.ps1").read_text(encoding="utf-8"), encoding="utf-8")
            (source / "update.bat").write_text((ROOT / "packaging" / "update.bat").read_text(encoding="utf-8"), encoding="utf-8")
            (target / "TeleBit.exe").write_text("old-exe", encoding="utf-8")
            (target / "README.txt").write_text("old-readme", encoding="utf-8")
            data = target / "data"
            data.mkdir()
            (data / "telebit.db").write_text("keep-db", encoding="utf-8")
            (data / "license.dat").write_text("keep-license", encoding="utf-8")
            sessions = data / "sessions"
            sessions.mkdir()
            (sessions / "telebit.session").write_text("keep-session", encoding="utf-8")
            script = source / "update.ps1"
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(script),
                    "-Target",
                    str(target),
                    "-NoStart",
                    "-NoStop",
                ],
                cwd=source,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual((target / "TeleBit.exe").read_text(encoding="utf-8"), "new-exe")
            self.assertEqual((target / "ui" / "index.html").read_text(encoding="utf-8"), "new-ui")
            self.assertEqual((data / "telebit.db").read_text(encoding="utf-8"), "keep-db")
            self.assertEqual((data / "license.dat").read_text(encoding="utf-8"), "keep-license")
            self.assertEqual((sessions / "telebit.session").read_text(encoding="utf-8"), "keep-session")
            backups = list(data.glob("update-backup-*"))
            self.assertEqual(len(backups), 1)
            self.assertEqual((backups[0] / "telebit.db").read_text(encoding="utf-8"), "keep-db")


if __name__ == "__main__":
    unittest.main()
