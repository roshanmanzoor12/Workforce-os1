# Gronotix Docker Desktop deployment

Run from a fresh checkout on the Windows machine with Docker Desktop running Linux containers and Compose v2. Keep the current Gronotix infrastructure running. This stack adds only web and backend containers. It does not run migrations, create a control database, or modify William. Back up existing databases before the first production run. FastAPI startup checks the database and may ensure its storage bucket exists.

## Local configuration

Use an existing private, UTF-8 backend dotenv file outside the checkout. If necessary make a dedicated copy at C:\gronotix-local\workspace.backend.env. Never commit or share the file. Use literal values, no variable substitutions.

- Provide CONTROL_DATABASE_URL pointing at the existing local control database with URL-encoded credentials, or POSTGRES_USER, POSTGRES_PASSWORD and CONTROL_DATABASE_NAME. Verify the database name first. POSTGRES_ADMIN_URL is optional for separate local admin credentials.
- Provide the existing private JWT_SECRET (32+ characters), S3_ACCESS_KEY, S3_SECRET_KEY and S3_BUCKET. Use the existing region and Redis settings if customized. No example passwords are accepted as a substitute for the actual credentials.
- Internal addresses are postgres:5432, redis:6379 and objectstore:8333. Both database URLs are routed to this local PostgreSQL cluster. Only use credentials for this deployment.
- Reuse optional SMTP, email and OAuth settings as needed. Register the HTTPS callbacks from compose.yaml with each provider. Other integrations need separate review. The internal storage URL is not a public URL for browser-facing presigned uploads or downloads.

## Run in Windows PowerShell

From the repository root, use the same absolute file path for both runs. The first command validates the network, builds images and tests the configuration without starting the stack.

    .\deploy\gronotix\Start.ps1 -BackendEnv C:\gronotix-local\workspace.backend.env -CheckOnly
    .\deploy\gronotix\Start.ps1 -BackendEnv C:\gronotix-local\workspace.backend.env

If the file is missing the launcher lists possible paths only. Do not use a frontend env file. When rerunning, use the repository root or the absolute script path. Both published ports bind only to loopback. Existing containers using 3001 or 18001 must be identified before proceeding. Leave 3000 and 8001 alone.

Verify http://127.0.0.1:3001/login, test a real sign-in and check tenant permissions, logout, uploads and WebSockets. The launcher checks HTTP readiness but cannot validate these business operations. Check Docker Desktop logs locally if readiness fails. Do not share credentials or full logs.

## Cloudflare handoff

Rotate any exposed tunnel token and disconnect prior replicas before reconnecting with the new token. After local verification point the existing workspace hostname at HTTP 127.0.0.1:3001 when cloudflared runs on the Windows host. The frontend forwards /backend and /api/v1 to FastAPI. No database or storage port should be published through Cloudflare.

The homepage redirects to /login. The previous public overrides for / and /_next/static/* alone will still challenge /login. Add the exact /login path for public page display. Keep existing restrictions on other routes until sign-in APIs and application authorization have been verified. Do not add a blanket bypass. Verify that unauthenticated requests cannot access tenant data. Public page display alone does not enable employee sessions.

## Updates and rollback

The restart policy covers existing containers when Docker starts. Docker Desktop must itself run, and the computer must stay awake. After reviewing a GitHub update, run git pull --ff-only in the deployment checkout and rerun Start.ps1. No unattended execution of GitHub commits is enabled. To roll back, check out the previously tested revision and run the launcher again. To stop only this stack, from the same PowerShell session after launch use docker compose -p gronotix-app -f compose.yaml stop in this directory. Never remove the infrastructure volumes.

Run python test_config.py here with backend requirements installed to test credential mapping.
