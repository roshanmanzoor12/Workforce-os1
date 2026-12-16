"""Docker ingress policy for the workspace API and approved integrations."""
import re
from pathlib import Path

from dotenv import dotenv_values
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

DOMAIN = "api.gronotix.com"
INTERNAL = {"backend:18001", "127.0.0.1:18001", "localhost:18001"}
UUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
BASE = rf"/api/v1/workspaces/{UUID}/"
ENDPOINTS = {
    "GET": re.compile(BASE + rf"(?:api-key-auth/context|integrations/(?:employees(?:/{UUID})?|reports/catalog|analytics/overview))"),
    "POST": re.compile(BASE + r"integrations/reports/run"),
}


def approved_prefixes(value):
    items = {s.strip() for s in value.split(",") if s.strip()}
    if any(not re.fullmatch(r"wfos_[a-f0-9]{32}", s) for s in items):
        raise SystemExit("Invalid WF_APPROVED_KEY_PREFIXES. Use only public key prefixes.")
    return items


class Boundary:
    def __init__(self, app, approved):
        self.app = app
        self.approved = approved

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        host = hosts[0].lower() if len(hosts) == 1 else ""
        keys = headers.getlist("x-api-key")
        if host in INTERNAL and not keys:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        code, detail = 403, "Access denied"
        if host in (DOMAIN, DOMAIN + ":443"):
            route = ENDPOINTS.get(scope["method"])
            if not route or not route.fullmatch(scope["path"]):
                code, detail = 404, "Only approved integration endpoints are available."
            elif len(keys) != 1 or not keys[0]:
                code, detail = 401, "Request API access from the workspace administrator."
            elif keys[0].partition(".")[0] in self.approved:
                # This is an additional gate. The existing FastAPI dependencies
                # authenticate the whole key, workspace, expiry, revocation and scopes.
                return await self.app(scope, receive, send)
        response = JSONResponse({"detail": detail}, status_code=code,
                                headers={"Cache-Control": "no-store"})
        await response(scope, receive, send)


if __name__ == "__main__":
    import uvicorn
    from start_api import configure
    path = Path("/run/backend.env")
    configure(path)
    prefixes = approved_prefixes(dotenv_values(path, interpolate=False).get(
        "WF_APPROVED_KEY_PREFIXES") or "")
    from app.main import app
    uvicorn.run(Boundary(app, prefixes), host="0.0.0.0", port=18001,
                proxy_headers=False)
