# Deploying NOVA for free: Supabase + Render

This guide puts NOVA on the public internet using only free tiers:

| Piece | Service | Free-tier facts that matter |
|---|---|---|
| Web app + API | **Render** free web service (Docker) | 512 MB RAM, shared CPU; sleeps after ~15 min idle (first request then takes ~1 min); ephemeral disk |
| Data + original files | **Supabase** free PostgreSQL | 500 MB database; projects pause after ~1 week without activity (restore from the dashboard) |
| Generative AI | **Adaption** | your existing key; credits tracked with a total budget and a daily cap |

NOVA uses about 260 MB of RAM with the embedding model loaded, and stores **nothing** on Render's disk. Everything lives in Supabase: sources, chunks, vectors, knowledge units, discoveries, conversations, AI usage and the uploaded files themselves.

> Nothing in this guide has been executed yet. Each step that creates an account resource or publishes code needs the owner's go-ahead.

---

## 1. Supabase (database)

1. Create a free project at supabase.com. Pick a strong database password and a region near your Render region (for example *West US (North California)* with Render *Oregon*).
2. Open **Connect** and copy the **Session pooler** connection string. It looks like this:
   `postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres`
   Use the session pooler (port 5432) because Render has no IPv6 egress and Supabase's direct host is IPv6-only. NOVA adds `sslmode=require` automatically for remote hosts.
   Keep it as a **commented** line (`#DATABASE_URL=...`) in your local `.env`: local development then stays on SQLite, and you pass the URL explicitly only to migration commands.
3. Load the database from your laptop. The embedding runs locally, which is much faster than Render's shared CPU:

   ```powershell
   # build the data locally (fast) in a staging folder, then copy it in one transfer
   $env:NOVA_DATA_DIR = "$env:TEMP\nova-staging"; $env:NOVA_LLM_PROVIDER = "none"   # no AI credits needed
   .venv\Scripts\python scripts\nova_cli.py seed                          # fictional Altair Logistics demo
   .venv\Scripts\python scripts\nova_cli.py import-usage data\nova.db     # keep your AI credit history
   .venv\Scripts\python scripts\nova_cli.py copy-to-postgres "<url>" --dry-run   # read-only preview
   .venv\Scripts\python scripts\nova_cli.py copy-to-postgres "<url>"             # migrate schema + copy, then verify counts
   ```

   `copy-to-postgres` refuses to overwrite a target that already holds sources unless you pass `--replace`.

   If you skip this step, the server seeds itself on first boot (`NOVA_AUTOSEED=on`). That works, but takes several minutes on the free CPU.

Migration `002` enables Row Level Security and revokes the `anon` and `authenticated` roles. Supabase's public REST API therefore cannot read NOVA's tables. NOVA connects as the database owner and is unaffected.

**Optional: files in Supabase Storage.** Create a *private* bucket called `nova-documents` and set `NOVA_STORAGE=supabase`, `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` on Render. By default (`NOVA_STORAGE=db`) files are stored in Postgres, which is simpler and fine for a demo, given the 5 MB per-file upload limit.

## 2. Git repository (Render deploys from Git)

Render builds from a GitHub, GitLab or Bitbucket repository. A **private** repository is fine.

- `.gitignore` already excludes `.env`, `data/` and `.venv/`. Check `git status` before the first commit, and never commit `.env`.
- `.env.example` must contain no real keys. It is the template that gets committed.

## 3. Render (web service)

1. Check that `region` in `render.yaml` matches your Supabase region (Supabase `eu-west-1` pairs with Render `frankfurt`). Then go to **New → Blueprint**, select the repository, and Render reads `render.yaml`.
2. Fill in the two secrets it asks for:
   - `DATABASE_URL`: the session-pooler URI from step 1;
   - `ADAPTION_API_KEY`: your key.
3. `NOVA_ADMIN_TOKEN` is generated automatically. Copy it from **Environment** after creation and keep it private.
4. Deploy. The health check is `GET /healthz`. `GET /api/health` also checks the database and reports the schema version.

Defaults set in `render.yaml`:

| Variable | Value | Why |
|---|---|---|
| `NOVA_ENV` | `production` | Requires Postgres; enables the admin token, rate limits, HSTS and the demo banner; turns off API docs and Ollama |
| `NOVA_DAILY_CREDIT_CAP` | `2` | Bounds spend from strangers: at most ≈ 2 credits per day, ≥ 62 days for the 125 budget |
| `NOVA_LLM_EXTRACTION` | `off` | Visitor uploads use the free local extractor; credits go to answers |
| `NOVA_AUTOSEED` | `on` | An empty database gets the sample organisation |

## 4. After the deploy

1. Open the site. In **Settings**, paste the admin token and choose **Unlock** (the token is kept only in that browser tab).
2. Choose **Test connection** (about 20 tokens). The UI only confirms that the provider responds; the model is set by `ADAPTION_MODEL` in the Render environment, and usage is read with `GET /api/usage` (admin token).
3. Ask a sample question, for example *"How did we stop the billing webhook retry storm?"*, and check the `[S#]` citations.
4. In **Discover**, confirm that the seeded discoveries (about 15) are present.
5. Run the end-to-end check from your laptop. It makes 37 checks, uploads two small test files and deletes them again:
   `$env:NOVA_ADMIN_TOKEN="<token>"; .venv\Scripts\python scripts\smoke_test.py https://<app>.onrender.com` (add `--ai` for one AI answer, about 0.0003 credits).
   Without the admin token, add `--read-only` so no test uploads are left on the public demo.

## Security model for a public demo

- **Secrets:** API keys and the admin token come only from environment variables. They are never returned by any endpoint (a test enforces this) and never logged; request logging of provider URLs is silenced.
- **Admin token:** required for every action that changes settings, spends credits on the operator's behalf, deletes or wipes data, re-indexes or seeds. Without a token configured, production disables these actions entirely.
- **Visitors** can ask, search, use the radar, upload files and give feedback:
  - AI calls are limited to 40 per hour per IP, and when the limit is hit, answers degrade to extractive instead of failing;
  - uploads are limited to 20 per hour per IP, 5 MB and 10 files per request;
  - the daily credit cap is the hard backstop, because IP-based limits can be evaded.
- **Conversations** are private to each browser (an anonymous id in `localStorage`). They are not authentication.
- **Personas** demonstrate role-based retrieval. They are a visibility filter selected in the UI, not access control. Do not upload confidential material to the public demo: the banner says so.
- **Downloads** of original files are always served as attachments (`application/octet-stream`), so uploaded HTML cannot run on NOVA's origin.
- **Headers:** a strict Content-Security-Policy (no inline scripts), `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and HSTS.
- **Ollama / local models** are refused in production even if configured.

## Operations

| Task | How |
|---|---|
| See credit use | `scripts/nova_cli.py usage` or `GET /api/usage` with the admin token (not shown in the UI) |
| Raise or lower the caps | Settings (admin) or the Render environment |
| Schema changes | Add `backend/nova/migrations/{sqlite,postgres}/NNN_name.sql`. Migrations apply automatically at start-up and are recorded in `schema_migrations` |
| Back up | Supabase dashboard (the free tier has no automatic backups), or `pg_dump` with the session-pooler URI |
| Supabase paused after inactivity | Restore it in the Supabase dashboard. `/api/health` returns 503 meanwhile, while `/healthz` stays up so Render does not restart-loop |
| Rotate the Adaption key | Change `ADAPTION_API_KEY` on Render. The new value takes effect on the next restart |
| Reset the demo | Settings → Wipe all knowledge → Load sample organisation (admin) |
