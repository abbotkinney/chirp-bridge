import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("oscar.py")

class StatusExportTests(unittest.TestCase):
    def test_export_is_aggregated_and_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["OSCAR_DB"] = str(Path(tmp) / "oscar.sqlite3")
            def run(*args):
                return subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                    text=True, capture_output=True, check=True)
            run("add-pool", "--provider", "PRIVATE_PROVIDER_LABEL", "--resource", "api_calls",
                "--capacity", "100", "--unit", "calls", "--source", "https://private.example/quota")
            pool = json.loads(run("report").stdout)["pools"][0]
            run("record", "--pool", pool["id"], "--amount", "12", "--task", "PRIVATE_TASK",
                "--note", "PRIVATE_NOTE")
            target = Path(tmp) / "public" / "status.json"
            run("export-status", "--output", str(target))
            raw = target.read_text()
            data = json.loads(raw)
            self.assertEqual(data["schema_version"], 1)
            self.assertEqual(data["policy"]["budget_ceiling_usd"], 0)
            self.assertEqual(data["summary"]["pool_count"], 1)
            self.assertEqual(data["resources"][0]["used"], 12)
            for secretish in ("PRIVATE_PROVIDER_LABEL", "PRIVATE_TASK", "PRIVATE_NOTE",
                              "private.example", pool["id"]):
                self.assertNotIn(secretish, raw)
            self.assertTrue(data["privacy"]["provider_names_included"] is False)

    def test_empty_database_exports_empty_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["OSCAR_DB"] = str(Path(tmp) / "empty.sqlite3")
            target = Path(tmp) / "status.json"
            subprocess.run([sys.executable, str(SCRIPT), "export-status", "--output", str(target)],
                env=env, text=True, capture_output=True, check=True)
            data = json.loads(target.read_text())
            self.assertEqual(data["summary"]["pool_count"], 0)
            self.assertEqual(data["resources"], [])

if __name__ == "__main__":
    unittest.main()
