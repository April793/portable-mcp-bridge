# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from source_probe import SourceProbe


class PersistentSourceProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.key_path = self.root / "private" / "source.key"
        self.meta = {"openai/session": "private-session-example"}

    def test_restart_stable_and_private_atomic_creation(self):
        first = SourceProbe(key_path=self.key_path).observe(self.meta)
        original = self.key_path.read_bytes()
        second = SourceProbe(key_path=self.key_path).observe(self.meta)
        self.assertEqual(first, second)
        self.assertEqual(first["scope"], "persistent_session")
        self.assertRegex(first["source_key_id"], r"^[0-9a-f]{32}$")
        self.assertRegex(first["session_tag"], r"^[0-9a-f]{32}$")
        self.assertEqual(len(original), 32)
        self.assertEqual(stat.S_IMODE(self.key_path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.key_path.parent.stat().st_mode), 0o700)
        self.assertEqual(self.key_path.read_bytes(), original)
        self.assertEqual(list(self.key_path.parent.iterdir()), [self.key_path])

    def test_concurrent_initialization_uses_one_key_without_replacement(self):
        def initialize(_):
            return SourceProbe(key_path=self.key_path).observe(self.meta)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(initialize, range(16)))
        self.assertTrue(all(result == results[0] for result in results))
        self.assertEqual(list(self.key_path.parent.iterdir()), [self.key_path])

    def test_missing_bad_and_claimed_metadata_never_generate_tag(self):
        probe = SourceProbe(key_path=self.key_path)
        invalid = [
            None,
            {},
            {"session_tag": "a" * 32},
            {"openai/session": None},
            {"openai/session": 123},
            {"openai/session": ""},
            {"openai/session": "x" * 4097},
            {"openai/session": "\ud800"},
            {"openai/session": "汉" * 2000},
        ]
        for metadata in invalid:
            with self.subTest(metadata_type=type(metadata).__name__):
                self.assertIsNone(probe.observe(metadata)["session_tag"])
        self.assertNotEqual(
            probe.observe(self.meta)["session_tag"],
            probe.observe({"openai/session": "other-session"})["session_tag"],
        )

    def test_metadata_model_extra_supported(self):
        class Metadata:
            model_extra = {"openai/session": "private-session-example"}

        probe = SourceProbe(key_path=self.key_path)
        self.assertEqual(probe.observe(Metadata()), probe.observe(self.meta))

    def test_key_rotation_changes_identifier_and_tag(self):
        first = SourceProbe(key_path=self.key_path).observe(self.meta)
        self.key_path.unlink()
        second = SourceProbe(key_path=self.key_path).observe(self.meta)
        self.assertNotEqual(first["source_key_id"], second["source_key_id"])
        self.assertNotEqual(first["session_tag"], second["session_tag"])

    def test_bad_key_permissions_and_lengths_fail_closed(self):
        SourceProbe(key_path=self.key_path)
        self.key_path.chmod(0o644)
        with self.assertRaises(ValueError):
            SourceProbe(key_path=self.key_path)
        self.key_path.chmod(0o600)
        for length in (0, 16, 31, 33, 1024):
            self.key_path.write_bytes(b"x" * length)
            with self.subTest(length=length), self.assertRaises(ValueError):
                SourceProbe(key_path=self.key_path)
            self.assertEqual(self.key_path.read_bytes(), b"x" * length)

    def test_bad_directory_permissions_fail_without_repairing(self):
        self.key_path.parent.mkdir(mode=0o755)
        self.key_path.parent.chmod(0o755)
        with self.assertRaises(ValueError):
            SourceProbe(key_path=self.key_path)
        self.assertEqual(stat.S_IMODE(self.key_path.parent.stat().st_mode), 0o755)
        self.assertFalse(self.key_path.exists())

    def test_symlink_key_and_directory_rejected(self):
        SourceProbe(key_path=self.key_path)
        link = self.key_path.parent / "linked.key"
        link.symlink_to(self.key_path)
        with self.assertRaises((OSError, ValueError)):
            SourceProbe(key_path=link)
        directory_link = self.root / "linked-directory"
        directory_link.symlink_to(self.key_path.parent, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            SourceProbe(key_path=directory_link / self.key_path.name)

    def test_nonregular_key_rejected(self):
        self.key_path.parent.mkdir(mode=0o700)
        self.key_path.mkdir(mode=0o700)
        with self.assertRaises((OSError, ValueError)):
            SourceProbe(key_path=self.key_path)
        self.key_path.rmdir()
        os.mkfifo(self.key_path, 0o600)
        with self.assertRaises(ValueError):
            SourceProbe(key_path=self.key_path)

    def test_returns_no_original_session_or_key_and_stores_no_session(self):
        result = SourceProbe(key_path=self.key_path).observe(self.meta)
        key = self.key_path.read_bytes()
        serialized = json.dumps(result)
        self.assertNotIn(self.meta["openai/session"], serialized)
        self.assertNotIn(key.hex(), serialized)
        self.assertNotIn(self.meta["openai/session"].encode(), key)
        self.assertFalse(result["authorization_enforced"])
        self.assertEqual(
            set(result),
            {
                "session_meta_present",
                "session_meta_is_string",
                "session_tag",
                "authorization_enforced",
                "scope",
                "source_key_id",
                "project_membership",
            },
        )

    def test_ephemeral_compatibility_and_conflicting_configuration(self):
        first = SourceProbe(secret=b"old-test-secret").observe(self.meta)
        second = SourceProbe(secret=b"old-test-secret").observe(self.meta)
        self.assertEqual(first, second)
        self.assertEqual(first["scope"], "correlation_only_same_boot")
        self.assertIsNone(first["source_key_id"])
        self.assertNotEqual(
            SourceProbe().observe(self.meta)["session_tag"],
            SourceProbe().observe(self.meta)["session_tag"],
        )
        with self.assertRaises(ValueError):
            SourceProbe(secret=b"x" * 32, key_path=self.key_path)
        self.assertFalse(self.key_path.exists())


if __name__ == "__main__":
    unittest.main()
