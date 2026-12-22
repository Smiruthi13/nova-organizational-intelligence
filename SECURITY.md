# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Report them privately through
GitHub: **Security → Report a vulnerability** on this repository. You should receive a reply
within a few days. Please include steps to reproduce and the affected endpoint or file.

## Scope

The public demo runs the `main` branch on Render with a Supabase PostgreSQL database. In scope:

- exposure of secrets (API keys, the database URL, the admin token);
- bypassing the admin token, persona scoping or per-client conversation isolation;
- stored or reflected XSS in the web UI;
- ways to spend AI credits beyond the configured budget, daily cap or rate limits.

Out of scope: denial of service against the free hosting tier, and findings that require a
compromised operator machine.

## How NOVA handles secrets

- Keys and connection strings are read only from environment variables (`.env` locally, the
  Render dashboard in production). `.env` is git-ignored; `.env.example` holds placeholders only.
- No API response ever includes a key; a test enforces this (`tests/test_llm.py`).
- In production every configuration, seeding, deletion and wipe action requires the
  `X-Nova-Admin` token, compared in constant time.
- AI usage, credits and model details are tracked server-side and shown only to administrators.
- All NOVA tables in Supabase have row-level security enabled and no grants for the public
  `anon` / `authenticated` roles; NOVA connects with its own server-side credentials.

See [docs/DEPLOY.md](docs/DEPLOY.md#security-model-for-a-public-demo) for the full security model.
