# SpotBack — Lost Something? Let's Bring It Back.

A Lost & Found platform: missing/found reports, private **item sighting** leads, **proof-of-ownership** claims, private messaging,
explained smart matching, map view, and a fully separate admin portal. Flask + SQLAlchemy, vanilla JS, Leaflet/OpenStreetMap, Chart.js.

## Local setup
```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                  # for local use set FLASK_ENV=development, STORAGE_BACKEND=local
flask --app app init-db                               # dev only: creates tables + default categories
flask --app app create-admin --email you@example.com  # prompts for a password (min 12 chars)
AUTO_PUBLISH=true flask --app app run --debug         # AUTO_PUBLISH publishes reports without admin approval (demo only)
pytest                                                # full test suite
```
* Users: `/register`, `/login`. Admin portal: `/admin/login` (there is **no** public admin registration and no default credentials).
* Without `MAIL_SERVER`, password-reset emails are not sent; in development the link is printed to the server log.

## Database & migrations
Production uses migrations, not `create_all`:
```bash
flask --app app db upgrade            # apply (Render does this at build time)
flask --app app seed-categories       # idempotent default categories
flask --app app db migrate -m "msg"   # after you change models.py; review the generated file
```

## Environment variables
See `.env.example`. Required in production: `FLASK_ENV=production`, `FLASK_SECRET_KEY`, `DATABASE_URL`, `STORAGE_BACKEND=s3`,
`S3_BUCKET`, AWS-style credentials. **The app refuses to start in production** with a missing/weak secret key or local-disk storage.
Never commit `.env`, keys or passwords (`.gitignore` already excludes them).

## File storage (important)
Uploads and evidence are private: stored under random names and streamed only after an authorisation check.
Render's disk is ephemeral, so production must use an S3-compatible **private** bucket (AWS S3, Cloudflare R2, Backblaze B2, MinIO…).
Set `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_REGION`, credentials, and `S3_ENDPOINT_URL` for non-AWS providers. Keep the bucket **private**
(no public access, no public URLs). Housekeeping: `flask --app app cleanup-uploads` removes files no database row references.

## GitHub
```bash
git init && git add . && git commit -m "SpotBack"
git branch -M main && git remote add origin https://github.com/<you>/spotback.git && git push -u origin main
```
Check `git status` shows no `.env`, `*.db` or `private_uploads/` first.

## Deploy on Render
1. Render dashboard → **New → Blueprint** → pick the GitHub repo. `render.yaml` creates the web service and a PostgreSQL database.
2. Create a private S3-compatible bucket and an access key limited to that bucket.
3. In the service's **Environment** tab set the `sync: false` variables: `S3_BUCKET`, `S3_REGION`, `S3_ENDPOINT_URL` (if needed),
   `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `ADMIN_EMAIL`, and optionally `MAIL_*`.
4. Deploy. The build runs `db upgrade` and `seed-categories`.
5. Open the service **Shell** and run `flask --app app create-admin --email $ADMIN_EMAIL` (enter the password at the prompt).
6. Visit `/admin/login`. Set site text, announcement and categories under **Settings** / **Categories**.
Free-tier web services sleep when idle and free databases can expire: check Render's current terms before relying on them for a live demo.

## Security summary
Server-side role checks on every route (admin vs user), ownership/participant checks on items, claims, sightings, messages and every file
download, CSRF on all forms, hashed passwords, HTTP-only/SameSite/Secure cookies, login and form rate limits, content-based upload validation
(JPEG/PNG/WEBP/PDF, 5 MB), parameterised queries, auto-escaped templates, CSP + security headers, single-use expiring reset links,
append-only admin audit log. The test-suite includes privilege-escalation, cross-user access, CSRF, XSS, SQL-injection, hostile-upload and
route-audit tests.

## Known limitations
* **Not verified in real browsers or on PostgreSQL.** Tests ran on SQLite and Flask's test client; layouts, animations, maps and Chart.js
  were not visually checked. Migrations were generated on SQLite. Do a manual pass on desktop/tablet/phone and a first deploy before demoing.
* CSP still allows `'unsafe-inline'` scripts/styles (templates use inline handlers); tightening needs nonces.
* Rate limits are per-process unless `RATELIMIT_STORAGE_URI` points at Redis.
* No email verification at sign-up; password-reset email needs SMTP configured.
* Messages need a page reload (no live updates). Sighting/claim contact never reveals email or phone.
* Logo is a text/emoji setting (no image upload); no notification templates; no dashboard recovery-timeline; icons are emoji (Lucide not used).
* Match scoring thresholds are rules of thumb: review them against real data.
* Admin accounts are created only via CLI (no in-panel admin management).
