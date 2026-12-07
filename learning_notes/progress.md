# Learning the Vision Park platform: tutor notes

Notes for Claude, to continue the step-by-step walkthrough of this codebase in a later session.
Last session: 2026-12-04.

## How to teach (the learner's rules)

- The learner is not a coder. Knows some Python, no JavaScript.
- Go **one step at a time**. After each step, ask them to explain it back in their own words.
- **Do not move to the next step until they have explained the current one correctly.** If part of the answer is
  wrong or missing, correct that part and ask a short redo of just that part.
- Explain what the code does, **where data comes from and where it goes**, with links to real files and lines.
- **Start every new session with a few short recap questions** on earlier sessions, then continue with new material.

What works well with this learner:
- Analogies: session = shopping basket; `alembic_version` = plaque on the wall; migrations = numbered renovation
  log; history rows = sticky notes stuck onto a container; foreign key = VLOOKUP key column that is enforced.
- Python comparisons (class = table, `import` = how `models.py` is used, view = function that returns a computed
  DataFrame).
- Small tables comparing two similar things (config.py vs settings table, Postgres accounts vs Keycloak roles).
- They ask "what happens when it fails, who is notified?". Answer those by tracing the real code, not guessing.

## Roadmap and progress

| Phase | Topic | Status |
|---|---|---|
| 1 | Big picture: intake, database, web app, all in one process (`app/main.py`) | ✅ done |
| 2 | The data: tables, SQLAlchemy, sessions, migrations, foreign keys, settings, reporting | ✅ done |
| 3 | A container's life: statuses and the rules between them (`app/domain.py`, `app/services/workflow.py`) | ✅ done |
| 4 | Mail intake in detail: Graph, PDF parsers, LLM fallback, review queue (`app/services/intake.py`, `app/parsers/`) | next |
| 5 | The server API: how the browser calls `/api/...` and gets answers (FastAPI, `app/api/`) | |
| 6 | Sign-in and roles (Keycloak, `app/auth.py`, `web/js/auth.js`) | |
| 7 | The web app in the browser (Preact, `web/js/`), explained from Python | |
| 8 | Live updates (SSE, `app/events.py`), notification mails (`app/services/mailer.py`), scheduler (`app/scheduler.py`) | |
| 9 | Running it: Docker, `.env`, deployment (`deploy/ubuntu.md`) | |

## Open question at the end of the last session

None. Phase 3 was finished and fully explained back on 2026-12-04. Start the next session with recap questions
(include 1-2 from Phase 3), then begin Phase 4.

## What has been covered (with the learner's understanding)

### Phase 1: big picture
- Three parts around one database: mail intake (every minute, reads PDF receipts from shipping@), Postgres, web app.
- Flow: email → intake parses PDF → container row with status "Ready" → staff move it forward in the web app →
  reports read the database.
- Unreadable PDF: template parsers → optional LLM (only if configured) → "Needs review" queue, handled by a
  **management** user in the web app (`web/js/views/review.js` → `POST /api/intake/documents/{id}/resolve`,
  `app/api/intake.py:63`). First look at the pattern screen → `/api/...` → Python function → database.
- `app/main.py` starts the scheduler (line 34), registers API routers (55-56), serves `web/` (59).

### Phase 2.1: core tables, SQLAlchemy, migrations
- `app/models.py`: each class = table, attribute = column, object = row. `Mapped[str | None]` = may be empty.
- Core tables: `containers` (current state, overwritten, never deleted by the app), `gates`,
  `container_events` (append-only history; `actor` = Keycloak login, `actor_name` = person picked on the tablet).
- `UniqueConstraint(..., name="uq_container_order")`: the name is the name of the **rule**, not a column. Duplicate
  protection has three layers: email id in `intake_messages.internet_message_id` (unique), the check in
  `intake.py:72-75`, and finally the unique constraint (`IntegrityError` / `UniqueViolation`).
- `models.py` is **imported**, never run. Session flow (`app/db.py`): `Container(...)` maps values → `add()` puts it
  in the basket only → `flush()` sends the INSERT, Postgres checks rules and gives the id, still private →
  `commit()` makes it permanent → `rollback()` cancels everything since the last commit, flushed rows included.
  In intake, one basket = one whole email.
- Tables are built by **Alembic migrations** (`migrations/versions/0001_initial.py`), not by `models.py`
  (exception: tests use `create_all`, `tests/conftest.py:28`).
- Alembic = a Python package (`requirements.txt`), version control for database **structure**. At start the
  Dockerfile runs `alembic upgrade head`, which only reads the version number in `alembic_version`. `--autogenerate`
  compares `models.py` with the real tables (`env.py` `target_metadata`). We use migrations instead of
  recreating tables because recreating would destroy the data.
- Adding a column: change `models.py` → `alembic revision --autogenerate` → review the file → `upgrade head`.
  Reporting views list columns by name, so they must be updated too.
- Dockerfile: build steps (`FROM`, `RUN pip install`, `COPY`) happen once; `CMD` runs on every start.

### Phase 2.1 extra: what happens when intake fails (learner asked)
- Per-email error (`intake.py:180-188`): rollback, log, save an `intake_messages` row with status `error`, mark the
  mail unread and leave it in the inbox; other emails continue.
- No automatic retry: the error row makes the next run skip it. An **admin** presses Retry
  (`app/api/intake.py:118`), which deletes the error row, so the next run picks the mail up again, only if it is
  within `intake_lookback_hours` = 72. Older: upload the PDF by hand (`app/api/intake.py:96`).
- Whole-run failure (`intake.py:205`): nothing is recorded per email, so it retries by itself next minute.
- **Gap found:** nobody is notified. The System-screen banner (`status_info`) is in memory only and is overwritten
  by the next clean run. Possible later exercise to build together: admin alert email on intake errors, an error
  badge like "Needs review", automatic retry for temporary errors.

### Phase 2.2: supporting tables, foreign keys, settings
- Chain: `intake_messages` (1 per email) → `intake_documents` (1 per PDF; stores path, sha256, parser,
  extracted JSON, status) → `containers` (1 per order; one PDF can hold several orders) → `container_events`.
  `external_orders` = customer drops, never containers.
- Foreign key = a column holding another row's id, and the database enforces that the row exists. The id is unique
  in its own table, but the pointer column can repeat (one-to-many).
- `ondelete` reacts when the row being **pointed at** is deleted: `CASCADE` (deleting a container deletes its
  events), `SET NULL` (deleting a document keeps the container, pointer becomes empty). The learner first had the
  direction reversed, then fixed it.
- `staff` = names in the tablet picker. `settings` = key + JSON value.
- Two kinds of settings: `app/config.py` (technical, from `.env`, default in code, override in `.env`, needs a
  restart, holds secrets) vs `app/settings_store.py` + `settings` table (business, Admin page, immediate; only
  changed keys are stored; `put()` rejects unknown keys).

### Phase 2.3: reporting
- `deploy/sql/setup.sql`: Postgres accounts `visionpark` (the app, read/write) and `visionpark_reporting`
  (read-only, also for future views via `ALTER DEFAULT PRIVILEGES`). These are different from Keycloak roles.
- Views (`0001_initial.py:144-182`): `v_containers` (local dates, durations in hours, emptying minus pause),
  `v_container_events` (history plus container numbers), `v_gate_daily` (built on `v_containers`). They store no
  data and are recalculated on every read. Times are stored in UTC; `*_local` columns are Copenhagen time.
- Fallback: `GET /api/export/containers.csv` (`app/api/exports.py`), allowed with `EXPORT_API_KEY` or the
  management role; `;` separator, comma decimals, BOM.
- The learner answered the view and account questions correctly.

### Phase 2.3 follow-up (2026-12-04): Alembic flow, config.py vs .env
- First answer mixed up the commands (thought `alembic upgrade head` creates the file) and thought editing
  `0001_initial.py` would destroy data. Corrected; redo was right: `alembic revision -m ... --rev-id 0002` creates
  the file, `alembic upgrade head` runs it; on production the Dockerfile `CMD` runs it on every start
  (`docker compose up -d --build`). Editing 0001 is ignored on production (plaque) but runs on a fresh database →
  drift; code using the column then fails with "column does not exist" and rolls back.
- Intake interval: learner first thought it was on the Admin page. It is `intake_interval_seconds` in
  `app/config.py:48`, overridden by `.env` (`.env.example:27` already sets it), restart needed.
- Change `.env`, not `config.py`: `.env` overrides the default (so a `config.py` edit would do nothing), `config.py`
  is baked into the image (needs `--build`), `.env` is per server and holds secrets (gitignored). After editing
  `.env` use `docker compose up -d`, not `restart` (restart keeps the old env).
- Learner asked what `config.py` is for then. Answer (Excel template analogy: config.py = template with validation
  and pre-filled values, .env = one filled-in copy): lists which settings exist (`extra="ignore"` → a typo in `.env`
  is silently ignored), converts and validates types (`Literal[...]` stops startup on a bad `INTAKE_MODE`),
  provides defaults, single access point `get_settings()` with `@lru_cache` (read once → restart).

### Phase 3: container lifecycle (2026-12-04)
- Step 1, statuses (`app/domain.py`): class `S` = labelled box of fixed texts (typo protection: `S.REDY` crashes,
  `"Redy"` would be saved silently). Main path Ready → Driving to gate → Placed → Being emptied (⇄ paused) →
  Emptied → Driving from gate → Dropped for empty return; transfer side path (management only,
  `app/api/containers.py:102`). `ACTIVE_STATUSES` leaves out Returned (gone from the premises). `SID` = Power App
  numbers for sorting. Learner explained all correctly.
- Step 2, the recipe of every action (`workflow.py`, example `start_emptying` 190-196): `_lock` (fetch,
  `with_for_update` row lock so two tablets queue, check allowed statuses → `Conflict` 409) → `_set_status`
  (status, SID, timestamp) → gate patch → `_event` → `_commit` (commit, then mails, then SSE publish).
  `WorkflowError` → HTTP via `app/main.py:42`. Two layers: role check (who, 403, `containers.py` `Depends(GATE)`)
  and status check (when, 409). Learner raised the role layer by themself. Mails after commit: a DB change can be
  rolled back, a sent mail can't. Correct.
- Step 3, gates: gate row = whiteboard summary, a second copy of what containers say. Action→gate table (drive to →
  driving to gate, placed → occupied, start → Being emptied, pause/resume unchanged, finish → Ready for pickup,
  picked → empty via `_release`). Transfer: request changes no gate; at Drive to gate old gate → empty, new →
  driving to gate. `_target_gate` refuses blocked gates already at Drive to gate. `_release` only frees if the gate
  still shows this container. `expected_gate_state` recomputes from active containers (Fix gate, Unblock).
  Pause allowed once only (`workflow.py:201`). First answers half right (skipped "driving to gate", thought the block
  stopped at Placed, missed "from the containers"); redo correct.

## Recap question bank (pick 3-4 short ones at the start of a session)

- Name the three parts of the platform and the path one container's data takes.
- What does `db.add()` do, and what does `db.flush()` do? What does `rollback()` cancel?
- What is the `alembic_version` table, and what does `alembic upgrade head` look at when the app starts?
- One email with one PDF holding two orders: how many rows in which tables?
- Container 41 is deleted: what happens to its history, and why?
- Where do you change the forwarder list, and where do you change the intake interval? When does each take effect?
- An intake email fails. Where can you see it, and how is it processed in the end?
- What is a view, and why do Excel and Power BI use a separate Postgres account?
- Which command creates a migration file and which runs it? Who runs it on production?
- Why change `.env` rather than `config.py`? What happens with a typo in a `.env` variable name?
- A gate worker presses "Start emptying" on a container that is still "Ready". What stops it (two layers)?
- Transfer from gate 3 to 5: what do both gates show after each button press?
- Why are notification mails sent after `db.commit()`?

## Plan for Phase 4 (mail intake in detail)

- `app/scheduler.py`: intake job every `intake_interval_seconds`; modes off / shadow / live (`config.py:47`).
- `app/services/intake.py`: Graph fetch (senders, subject filter, lookback, archive folder in shadow mode) → one
  basket per email → PDF saved (sha256) → parsers in `app/parsers/` (template first) → optional LLM fallback →
  else "Needs review". Then container rows + "intake" event (line 76-82), mark read / move mail.
- Shadow mode vs live: what is and isn't touched.
- Review queue (`web/js/views/review.js`, `app/api/intake.py:63`), Retry (118), manual upload (96).
- Suggested check questions: what decides which parser reads a PDF? What happens in shadow mode to the mailbox?
- Possible build exercise from Phase 2.1: admin alert email on intake errors.

## Other things noticed (not yet discussed)

- `app/settings_store.py:15-16`: the `placedAtGate` recipient is `maha@schou.com`, while every other email uses
  `marh@`. The code comment flags it as a possible typo carried over from the Power App.
