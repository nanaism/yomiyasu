"""Check the shipped bytes and run the tools after extraction, outside the repo."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("package_openai", ROOT / "scripts/package_openai.py")
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)


class OpenAIPackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)

    def test_archives_contain_the_original_skill_bytes(self):
        paths = packager.build(ROOT, self.work / "out")
        expected = packager.package_files(ROOT)
        for path, prefix in zip(paths, ("yomiyasu/skills/yomiyasu/", "yomiyasu/")):
            with self.subTest(archive=path.name), zipfile.ZipFile(path) as archive:
                actual = {Path(name[len(prefix):]): archive.read(name) for name in archive.namelist()
                          if name.startswith(prefix)}
                if path.name == "yomiyasu-plugin.zip":
                    self.assertEqual(actual, expected)
                    manifest = json.loads(archive.read("yomiyasu/plugin.json"))
                    source = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
                    self.assertEqual(manifest["version"], source["version"])
                    self.assertEqual(manifest["author"], source["author"])
                    self.assertEqual(manifest["$schema"], packager.SCHEMA)
                    self.assertNotIn("skills", manifest)
                    interface = manifest["extensions"]["com.openai"]["interface"]
                    self.assertLessEqual(len(interface["shortDescription"]), 30)
                    self.assertEqual(set(archive.namelist()) - {prefix + p.as_posix() for p in expected},
                                     {"yomiyasu/plugin.json", "yomiyasu/LICENSE", "yomiyasu/UNICODE-LICENSE.txt"})
                else:
                    self.assertEqual(actual, expected)
                self.assertEqual(archive.testzip(), None)

    def test_reproducible_and_excludes_local_cache_files(self):
        source = self.work / "repo"
        shutil.copytree(ROOT / "skills", source / "skills")
        shutil.copytree(ROOT / "references", source / "references")
        shutil.copytree(ROOT / "scripts", source / "scripts")
        shutil.copytree(ROOT / ".claude-plugin", source / ".claude-plugin")
        for name in ("LICENSE", "UNICODE-LICENSE.txt"):
            shutil.copyfile(ROOT / name, source / name)
        first = packager.build(source, self.work / "first")
        cache = source / "skills/yomiyasu/scripts/__pycache__"
        cache.mkdir(exist_ok=True)
        (cache / "local.pyc").write_bytes(b"local cache")
        (source / "skills/yomiyasu/.env").write_bytes(b"local-only")
        second = packager.build(source, self.work / "second")
        self.assertEqual([path.read_bytes() for path in first], [path.read_bytes() for path in second])
        (source / "references/review-points.md").write_bytes(b"drift")
        with self.assertRaisesRegex(ValueError, "references/ differs"):
            packager.build(source, self.work / "bad")
        self.assertFalse((self.work / "bad").exists())

    @unittest.skipUnless(hasattr(os, "symlink") and os.name != "nt", "requires symlinks")
    def test_rejects_symlinked_resources(self):
        source = self.work / "repo"
        shutil.copytree(ROOT / "skills", source / "skills")
        path = source / "skills/yomiyasu/references/review-points.md"
        path.unlink()
        path.symlink_to(ROOT / "references/review-points.md")
        with self.assertRaisesRegex(ValueError, "Symlinks cannot be packaged"):
            packager.build(source, self.work / "bad")

    def test_extracted_plugin_checks_rewriting_composition_and_verification(self):
        plugin, _ = packager.build(ROOT, self.work / "out")
        with zipfile.ZipFile(plugin) as archive:
            archive.extractall(self.work / "installed")
        check = self.work / "installed/yomiyasu/skills/yomiyasu/scripts/yomiyasu_check.py"
        source = self.work / "original.md"
        final = self.work / "final.md"
        source.write_bytes("保存期間は3日です。\n".encode("utf-8"))
        final.write_bytes("保存期間は30日です。\n".encode("utf-8"))
        env = dict(os.environ, YOMIYASU_STATE_DIR=str(self.work / "state"), PYTHONUTF8="1")
        env.pop("YOMIYASU_SESSION", None)

        def run(*args):
            result = subprocess.run([sys.executable, str(check), *map(str, args)],
                                    cwd=self.work, env=env, capture_output=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

        result = run("run", "--source", source, "--final", final, "--json")
        self.assertTrue(any(risk["kind"] == "number" for risk in result["diff"]["meaning_risks"]),
                        "The extracted tool must flag the changed retention period")
        verified = run("verify", "--final", final, "--json")
        self.assertEqual(verified["status"], "executed")
        self.assertEqual(verified["final"]["sha256"], verified["record_final_sha256"])
        result = run("run", "--material", source, "--final", final, "--json")
        self.assertEqual(result["mode"], "compose")
        self.assertIsInstance(result["materials"], dict)


if __name__ == "__main__":
    unittest.main()
