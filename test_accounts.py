import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from accounts import Store, Problem


class AccountsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.data = self.root / "data"
        self.data.mkdir()

    def load(self):
        return Store(self.data, self.root, Path.write_bytes)

    def test_legacy(self):
        config = self.root / "config.json"
        config.write_text('{"api_key":"projectValue"}')
        store = self.load()
        self.assertEqual(store.rows(), [])
        store.write([dict(id="legacy", name="old", storage="project", provider="ElevenLabs",
                          enabled=True, default=True)])
        with self.assertRaises(Problem):
            store.resolve("legacy")
        store.manage(dict(action="delete", id="legacy"))
        self.assertEqual(self.load().rows(), [])
        self.assertTrue(config.exists())

    def test_user_first(self):
        (self.root / "config.json").write_text('{"api_key":"projectValue"}')
        (self.data / "config.json").write_text('{"api_key":"userValue"}')
        self.assertEqual(self.load().resolve("legacy"), "userValue")

    def test_service_boundary(self):
        store = self.load()
        rows = store.manage(dict(action="add", provider="OpenAI", key="testValue",
                                 name="Other", storage="file"))
        self.assertNotIn("testValue", json.dumps(rows))
        with self.assertRaises(Problem):
            store.resolve(rows[0]["id"])

    def test_keychain(self):
        vault = {}
        def mock(uid, action, value=None):
            if action == "add":
                vault[uid] = value
            elif action == "delete":
                del vault[uid]
            else:
                return vault[uid]
        with patch("accounts.keychain", mock):
            store = self.load()
            uid = store.manage(dict(action="add", provider="ElevenLabs", key="testValue",
                                    name="First", storage="keychain"))[0]["id"]
            self.assertEqual(self.load().resolve(uid), "testValue")
            self.assertEqual(store.manage(dict(action="rename", id=uid, name="New"))[0]["name"], "New")
            store.manage(dict(action="toggle", id=uid))
            with self.assertRaises(Problem):
                store.resolve(uid)
            store.manage(dict(action="delete", id=uid))
            self.assertEqual(vault, {})


if __name__ == "__main__":
    unittest.main()
