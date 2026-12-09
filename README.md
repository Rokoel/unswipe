# Unswipe — MVP demo

A Russian-language mobile-first web application and Telegram notification bot. PostgreSQL runs on the same host in Docker. No hosted database, analytics provider, or payment processor is used. **Demo payments do not charge money.**

## Quick start

Requirements: Docker Engine and Docker Compose v2.

```bash
git clone https://github.com/Rokoel/unswipe.git
cd unswipe
cp .env.example .env
```

Edit `.env`: set a strong `ADMIN_PASSWORD` and `DB_PASSWORD`. Then launch the website, database and bot/worker together:

```bash
docker compose up --build -d
```

Website: http://localhost:8000. Login at /login with the configured ADMIN_EMAIL and ADMIN_PASSWORD for the operator dashboard. The DB port is not exposed and the website binds to loopback by default. Keep the database volume when restarting.

### Telegram setup

1. Open @BotFather on Telegram and use /newbot. Choose a name and a unique bot username.
2. Copy the bot token to TELEGRAM_TOKEN in .env, and the username without @ to TELEGRAM_USERNAME.
3. Set PUBLIC_URL to the HTTPS address of the website (localhost links only work on the server).
4. Run docker compose up -d --force-recreate app worker.
5. Sign in as a guest, complete your profile, click «Подключить Telegram» and open the bot link. Press Start. Linking tokens expire after ten minutes.

The worker uses Telegram getUpdates polling, so the bot needs outbound HTTPS but no public webhook endpoint. Leave both Telegram variables empty to run in-app notifications only. Do not publish the token or commit .env.

### Demo data

```bash
docker compose exec app python -m scripts.seed_demo
```

Creates ten fictional guest profiles, two proposed groups of three and two proposed duos for a future slot, with a matching review ready in admin. Log in using demo01@unswipe.test through demo10@unswipe.test and DemoPassword123. To generate sixty profiles separately, use --users 60. The script is for a development database only; never run it against a real pilot database. Seed venues are starting candidates, not confirmed partners or guaranteed current prices.

Walkthrough: admin → slot marked matching → review venues → publish → log in as a demo guest → My meetings → test payment. For attendance and feedback, use a past meeting in a separate test environment. Normal booking closes 52 hours before the meeting.

### Maintenance

```bash
docker compose logs -f app worker
docker compose exec app python -m pytest -q
docker compose exec app python -m scripts.simulate_slot --users 60 --seed 1
docker compose restart
docker compose down
```

Avoid `docker compose down -v` unless intentionally deleting all data.

### Public deployment

Use a publicly resolvable domain, set DOMAIN=your-domain.example, SECURE_COOKIE=1 and PUBLIC_URL=https://your-domain.example. Allow ports 80/443 at the host firewall. Start the optional Caddy service with:

```bash
docker compose --profile https up --build -d
```

Caddy handles TLS and proxies to the internal app service. Do not expose PostgreSQL. Set BACKUP_PASSPHRASE to a strong independent secret to enable daily encrypted PostgreSQL dumps in the local backups volume. Keep the passphrase separately. No plaintext dump is written. Test restoration on an isolated database. The legal pages are placeholders requiring legal review before any public pilot.

## Architecture

FastAPI and Jinja2 server-rendered HTML, CSS and vanilla JavaScript; NetworkX duo matching and bounded group optimization; local PostgreSQL 16 accessed through SQLAlchemy 2 connection pooling and psycopg queries; APScheduler worker ticks every ten seconds and polls Telegram. Alembic migrations run automatically under a database advisory lock at startup. No external JavaScript CDN or metrics services. All analytics recorded locally.

## Current demo limitations

This implementation is a compact demo, not a fully validated production implementation of all clauses in MVP_SPEC. Matching uses maximum-weight matching for explicit duo preferences and bounded local search for groups. Operator overrides require a reason and cannot bypass safety exclusions. HTTPS and encrypted daily backups require environment configuration. Real Telegram delivery requires a bot token. The frontend uses vanilla JavaScript rather than HTMX. Database queries are explicit SQL rather than ORM models. TTRPG matching identifies the desired activity, but a game master and rules must still be arranged by the operator.

### Backups and restoration

Set BACKUP_PASSPHRASE in .env, then recreate the backup service. The backup container writes one encrypted PostgreSQL custom-format dump per UTC day to its local Docker volume. It never uploads anything. To restore, use an isolated test database and decrypt the dump to pg_restore; the restore must be performed by an administrator. Keep both the volume and the secret safe. Do not restore into a live database without a verified backup.

Matching simulator: add --range to print fill rates for 10–100 candidates.

## Demo acceptance checks

CI runs Ruff, matching coverage (at least 90%), PostgreSQL integration tests, and a Docker Compose smoke test. The synthetic lifecycle test creates 24 requests, publishes matching tables, pays for 20 seats through the HTTP endpoint, releases the remaining four and checks metrics. It also exercises reminder scheduling, mutually consented contact exchange, reporting, blocking and account deletion. The compose test enables a throwaway backup passphrase and verifies the encrypted dump's archive listing. Telegram uses an in-memory fake in CI; live delivery still requires your own bot token.

### Updating an existing install

```bash
git pull
docker compose up --build -d
```

Alembic upgrades the existing local database without deleting its volumes. Make a backup first. Set the new BACKUP_PASSPHRASE variable if you wish to enable encrypted backups. Do not copy the password from the CI test. Normal slots publish guest-visible seats at the configured notification time; seed_demo explicitly marks its synthetic slot as a demo, so the operator can demonstrate payment immediately.

### Testing notifications and appearance

After linking a Telegram account, send `/test` to the bot. It queues a test
notification through the same delivery pipeline as meeting reminders, and also
appears in the website inbox. From the server, alternatively run:

```bash
docker compose exec app python -m scripts.send_test_notification user@example.com
```

The worker must be running with a valid Telegram token. A queued notification
does not by itself prove delivery; check the linked Telegram chat.

The default recurring schedule remains Thursday 19:30 and Saturday 19:00
(Moscow time). The planning horizon defaults to 42 days and the list is capped
at 12 dates; both are configurable under admin settings. Registration cutoff
is separately configurable (default 52 hours).

Profiles support 3–10 interests and optional JPG, PNG or WebP photos (up to 5 MB).
Photos are resized to 384×384 and stored in local PostgreSQL. Confirmed
participants can view the names, photos and interests of other confirmed
participants at their own table; blocked or inactive users are excluded.
