import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from start_api import configure


class TestDockerConfiguration(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "backend.env"
        self.base = (f"JWT_SECRET={secrets.token_hex(32)}\nS3_ACCESS_KEY=a\n"
                     "S3_SECRET_KEY=b\nS3_BUCKET=demo\n")
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_reject_missing(self):
        self.path.write_text("")
        with self.assertRaises(SystemExit):
            configure(self.path)

    def test_internal_network(self):
        self.path.write_text(self.base +
            "CONTROL_DATABASE_URL=postgresql://user:p%40ss@127.0.0.1:15434/demo\n"
            "REDIS_URL=redis://localhost:16381/2\nDEBUG=true\n")
        configure(self.path)
        self.assertEqual(os.environ["CONTROL_DATABASE_URL"],
                         "postgresql+asyncpg://user:p%40ss@postgres:5432/demo")
        self.assertEqual(os.environ["REDIS_URL"], "redis://redis:6379/2")
        self.assertEqual(os.environ["S3_ENDPOINT"], "http://objectstore:8333")
        self.assertNotIn("DEBUG", os.environ)

    def test_refuse_remote(self):
        self.path.write_text(self.base + "CONTROL_DATABASE_URL=postgresql://a:b@external/demo")
        with self.assertRaises(SystemExit):
            configure(self.path)


if __name__ == "__main__":
    unittest.main()
