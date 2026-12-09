# MVP implementation decisions

- User amendments override the original specification; sections 14 and 15 are excluded.
- Group sizes use a slider from 2 to 6, with flexible preference of one person either side and a minimum group size of 3; networking never forms a duo.
- Explicit duo preferences use NetworkX maximum-weight matching; the remainder uses deterministic grouping and bounded swap improvement. Independent validation rejects invalid generated tables.
- Operators may override ordinary matching constraints with a recorded reason, but may never override blocks, past co-diner exclusions or invalid participant IDs.
- The demo seed slot can publish immediately; ordinary slots respect the configured visibility offset. The initial discount is reserved for the first outstanding seat to prevent simultaneous duplicate discounts.
- Local PostgreSQL only. No external analytics or actual payment processor. Telegram is an optional notifier; daily encrypted backups use a local Docker volume and independent passphrase.
- The website is server-rendered with Jinja2 and vanilla JavaScript; SQLAlchemy 2 manages connections, Alembic manages schema migrations and queries use explicit parameterized SQL.
- Venue budgets are illustrative and operators must verify price and booking availability. TTRPG activity matching does not automatically provide a game master.
- Legal content is a demo placeholder and requires review before public launch.
- Date generation defaults to 42 days and the booking list to 12 dates, both configurable independently of registration cutoff.
- The guest profile supports up to 10 interests and optional normalized local avatars. Confirmed table members can see one another's name, avatar and interests; no public avatar endpoint is provided.
- The Telegram /test command and operator CLI exercise the normal queued delivery path.
