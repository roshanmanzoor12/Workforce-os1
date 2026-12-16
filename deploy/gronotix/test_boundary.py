import unittest
from fastapi.testclient import TestClient
from api_boundary import Boundary, approved_prefixes
from app.main import app

PREFIX = "wfos_" + "a" * 32
BASE = "/api/v1/workspaces/00000000-0000-0000-0000-000000000001/"
CTX = BASE + "api-key-auth/context"


class TestIngress(unittest.TestCase):
    def setUp(self):
        self.api = TestClient(Boundary(app, {PREFIX}), base_url="https://api.gronotix.com")

    def test_no_access_by_default(self):
        self.assertEqual(approved_prefixes(""), set())
        with self.assertRaises(SystemExit):
            approved_prefixes(PREFIX + ".secret")

    def test_denied(self):
        self.assertEqual(self.api.get(CTX).status_code, 401)
        self.assertEqual(self.api.get(CTX, headers={"X-API-Key": "invalid"}).status_code, 403)
        self.assertEqual(self.api.get(CTX, headers={"X-API-Key": PREFIX + ".invalid"}).status_code, 401)

    def test_no_other_routes(self):
        for url in ("/", "/docs", "/api/v1/health/live", BASE+"api-keys", "/api/v1/auth/login"):
            self.assertEqual(self.api.get(url).status_code, 404)
        self.assertEqual(self.api.post(CTX).status_code, 404)

    def test_internal(self):
        client = TestClient(Boundary(app, {PREFIX}), base_url="http://backend:18001")
        self.assertEqual(client.get("/api/v1/health/live").status_code, 200)
        self.assertEqual(client.get(CTX, headers={"X-API-Key": PREFIX+".invalid"}).status_code, 403)
        self.assertEqual(client.get("/", headers={"Host":"unrecognized"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
