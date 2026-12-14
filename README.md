# Reputation OS

**Review. Respond. Resolve.**

Reputation OS is a multi-tenant reputation management application for restaurant and clinic chains. It gives the operations team a central place to collect and manage customer feedback and gives business owners a read-only view of outlet performance and suggested improvements. The service is intended to be operated by the Reputation OS team rather than requiring clients to manage their own reviews.

## Current functionality

| Module | Current scope |
|---|---|
| Authentication | Business registration, multi-outlet onboarding, Argon2 password hashing, login and role-based routing. |
| Direct customer reviews | Public outlet-specific review link; no customer account required; rating and feedback collection. |
| Review management | Internal review listing, draft and published response states, analysis status tracking. |
| AI response and analysis | Single Gemini structured-output call for eligible restaurant feedback; Pydantic validation of reply, sentiment, topics, severity, risk flags and risk score. |
| Business dashboard | Tenant-scoped, date/outlet/platform filters; rating, response, trend and outlet comparisons; CSV export. |
| Recommended next steps | Gemini recommendations from aggregate metrics and analysed topics, readable supporting evidence, 24-hour database cache and rule-based fallback. |

Google Business Profile and other external review-platform integrations, complaint ticket workflow, notifications, scheduled historical analysis and the full internal operations dashboard are future work, not included in the current implementation.

## Technology stack

- Python 3.10+ (use the version required by your existing project; 3.11+ recommended)
- Streamlit and pandas
- MySQL 8.0.16+ (the supplied dump uses MySQL 8.0.46)
- mysql-connector-python
- Google Gen AI SDK (`google-genai`), Gemini only
- Pydantic v2, argon2-cffi
- uv for dependency and environment management

## Project structure

Place the two files in this package at the root of your existing application. The tree below describes the current application structure; the package contains only the README and database bootstrap, not the complete application source.

```text
resturant-review/
├── main.py
├── setup.py                         # Database initialization/check
├── README.md
├── pyproject.toml
├── uv.lock
└── src/
    ├── config/
    │   └── ConfigHelper.py
    ├── infrastructure/
    │   └── db/
    │       └── MysqlHelper.py
    ├── schemas/
    │   └── review_schema.py
    ├── prompt/
    │   ├── prompt.py
    │   └── recommendation_prompt.py
    ├── services/
    │   ├── auth.py
    │   ├── customer_review.py
    │   ├── ai_response.py           # Shared GeminiClient in latest layout
    │   ├── ai_client.py             # Compatibility imports for recommendations
    │   ├── business_dashboard.py
    │   ├── ai_recommendations.py
    │   └── recommendation_service.py
    └── ui/
        ├── customer_page.py
        ├── reviews_page.py
        └── business_dashboard.py
```

## Local setup (Windows PowerShell)

Run commands from the existing project root, for example `D:\resturant-review`.

### 1. Dependencies

If the project already has `pyproject.toml` and a lockfile:

```powershell
uv sync
```

If required packages are missing, add them to the existing uv project:

```powershell
uv add streamlit pandas mysql-connector-python google-genai "pydantic>=2,<3" argon2-cffi
```

Keep any other dependencies used by your existing `ConfigHelper` or local modules. The exact original dependency manifest was not supplied. Anthropic is not required by the current Gemini-only workflow.

### 2. Configure MySQL and Gemini

Start MySQL Server. Use the application's existing `ConfigHelper().config` configuration source (the original configuration filename/loader was not supplied). The expected dictionary structure is:

```json
{
  "database": {
    "mysql": {
      "host": "localhost",
      "port": 3306,
      "username": "YOUR_MYSQL_USER",
      "password": "YOUR_MYSQL_PASSWORD",
      "database": "reputation_os"
    }
  },
  "gemini_api": {
    "credentials": ["YOUR_GEMINI_API_KEY"],
    "model": "YOUR_AVAILABLE_GEMINI_MODEL_ID"
  }
}
```

`port` is optional for setup (defaults to 3306); the original app's MySQL helper does not read it, so use the default port or update that helper too. Keep database credentials and API keys out of Git. Do not use a MySQL root account for the running application; grant the runtime account only the permissions it needs. Setup requires database/table creation permissions on `reputation_os` and access to schema metadata. The setup script connects to the server without selecting a database first, so it works for a fresh schema.

### 3. Initialize the database

```powershell
uv run python setup.py
```

The script creates `reputation_os` and five tables if they do not exist, in foreign-key dependency order. It does not drop, truncate, seed or overwrite existing tables/records. It checks required columns, JSON types, the writable sentiment column, the pending analysis default and key uniqueness. A failed check exits nonzero. It is safe to repeat creation on an already compatible schema.

Check an existing installation without writes or DDL:

```powershell
uv run python setup.py --check
```

This is an application-specific database bootstrap, **not** a setuptools installer; do not run `pip install .` or `python setup.py install` for it. It is not a versioned migration framework. Existing incompatible tables are reported rather than silently changed. MySQL DDL can implicitly commit, so back up existing databases before changes; a failed setup may have created some tables before failing.

### 4. Run the application

Keep AI auto-publication disabled while testing:

```powershell
$env:AUTO_PUBLISH_POSITIVE = "false"
uv run streamlit run main.py
```

Open `http://localhost:8501` for login/registration. Register a business with at least one outlet. For the direct customer form, use `http://localhost:8501/?outlet=1`, replacing `1` with an actual active outlet ID. The public form does not require login. The local URL is for local testing; use HTTPS, secure deployment and authorization controls before giving real users access.

## Database design

All tables use InnoDB and utf8mb4. The `reviews` DDL is taken from the latest provided dump (without the destructive DROP or imported records). The four other table definitions are reconstructed from existing application queries and prior cache requirements; compare with your production DDL before migrating an existing installation. No full database dump was supplied.

| Table | Primary purpose | Important relationships / constraints |
|---|---|---|
| `clients` | Restaurant or clinic business accounts | Integer primary key; active status |
| `users` | Client and operations team accounts | Optional client FK; unique email; roles client/admin/operator |
| `outlets` | Locations belonging to a business | Client FK; active status |
| `reviews` | Feedback, response lifecycle and AI intelligence | Outlet FK; optional responder user FK; unique outlet/platform/external review ID; rating 1–5; risk score 0–100 |
| `recommendation_cache` | Versioned Gemini recommendation results | Client FK; unique client/cache key; JSON payload and expiry index |

```mermaid
erDiagram
    CLIENTS ||--o{ OUTLETS : owns
    CLIENTS o|--o{ USERS : has
    OUTLETS ||--o{ REVIEWS : receives
    USERS o|--o{ REVIEWS : responds_to
    CLIENTS ||--o{ RECOMMENDATION_CACHE : caches
```

### Review intelligence and reply fields

| Column | Meaning |
|---|---|
| `sentiment` | Writable ENUM (positive, neutral, negative); the single AI sentiment field; nullable until analysed |
| `topics` | JSON array of objects with `topic` and `sentiment` |
| `severity` | Low, medium, high or critical |
| `risk_flags` | JSON array of potential risks; empty array means no flags detected |
| `risk_score` | Nullable unsigned integer, constrained to 0–100 |
| `analysis_status` | Pending, processing, completed, failed or skipped; default pending |
| `analysis_version`, `analyzed_at` | Classification provenance and timestamp |
| `response_draft`, `published_response` | Internal draft and published customer-facing reply |
| `response_status`, `responded_at`, `responded_by` | Reply lifecycle and audit fields |
| `is_public` | Default false; only eligible, consented restaurant feedback is public |

The existing dashboard calculates rating-based satisfaction (4–5 positive, 3 neutral, 1–2 negative). Topic analysis uses the stored AI topic sentiment. Do not describe rating-based metrics as AI sentiment. A review can contain multiple topics. Missing analysis and an empty risk list are different states.

### Existing database / migration notes

The setup targets the latest schema with **one writable `sentiment` column and no `ai_sentiment`**. Older versions of the generated `customer_review.py` still referenced `ai_sentiment`; make sure your local UPDATE uses `sentiment = %s` and the internal SELECT no longer includes `r.ai_sentiment`.

Inspect the live database first:

```sql
SHOW CREATE TABLE reputation_os.reviews;
SHOW CREATE TABLE reputation_os.recommendation_cache;
```

If an older `sentiment` column is STORED GENERATED, back up the table and convert it to a normal column once (the old generated VARCHAR can be retained as a writable VARCHAR):

```sql
ALTER TABLE reputation_os.reviews
    MODIFY COLUMN sentiment VARCHAR(10) DEFAULT NULL;
```

If the legacy `ai_sentiment` also exists, copy its values into the writable sentiment column before deciding whether to drop it. Do not run this against the latest schema without that column:

```sql
UPDATE reputation_os.reviews SET sentiment = ai_sentiment
WHERE ai_sentiment IS NOT NULL;
-- Only after verifying the copied data, updating all code, and backing up:
-- ALTER TABLE reputation_os.reviews DROP COLUMN ai_sentiment;
```

If an older reviews table lacks analysis fields, add **only the columns that are actually missing**, using the definitions in `setup.py`. For example:

```sql
ALTER TABLE reputation_os.reviews ADD COLUMN topics JSON DEFAULT NULL;
ALTER TABLE reputation_os.reviews ADD COLUMN analysis_status
    ENUM('pending','processing','completed','failed','skipped') NOT NULL DEFAULT 'pending';
```

Likewise, for an old cache table missing all three version/expiry columns, the one-time migration is:

```sql
ALTER TABLE reputation_os.recommendation_cache
    ADD COLUMN model_name VARCHAR(100) DEFAULT NULL,
    ADD COLUMN prompt_version VARCHAR(30) NOT NULL DEFAULT 'legacy',
    ADD COLUMN expires_at DATETIME NULL;
UPDATE reputation_os.recommendation_cache SET expires_at = NOW() WHERE expires_at IS NULL;
ALTER TABLE reputation_os.recommendation_cache MODIFY expires_at DATETIME NOT NULL;
```

Run `uv run python setup.py --check` again after any migration. The checker is a basic compatibility check, not a full validation of every constraint, privilege, index or data type.

## Processing workflow

```mermaid
flowchart TD
    A[Customer submits review] --> B[Validate outlet and store review]
    B --> C{Eligible for external AI?}
    C -- No --> D[Mark skipped; manual assessment]
    C -- Yes --> E[Gemini structured output]
    E --> F{Pydantic and safety checks pass?}
    F -- No --> G[Record failure; preserve review]
    F -- Yes --> H[Save analysis and reply draft]
    H --> I[Approved publication workflow]
    H --> J[Aggregate business dashboard]
    J --> K{At least 5 analysed reviews and 80% coverage?}
    K -- No --> L[Rule-based recommendations]
    K -- Yes --> M[Load valid cache or generate on request]
    M --> N[Display recommendations with source evidence]
```

Gemini is used for restaurant review replies and structured analysis. The latest recommendation service uses only aggregate metrics, outlet labels and analysed topics, not raw review text or reviewer names. Business/outlet labels and aggregates may still be sent to Gemini. The service checks minimum coverage, matching review counts and valid topic data. Invalid/unavailable AI output falls back to rule-based suggestions. Cache keys incorporate the business, filters, model, prompt version and evidence; expiry is 24 hours. Evidence references are validated, but suggested actions and narrative claims still need human review.

## Test and verification

Use fictional data in a separate development installation. `setup.py` creates no users, clients, outlets or reviews. Register a test business through the UI. Previously generated demo-user, synthetic-review and backfill SQL files are optional separate fixtures and are not executed by setup. Some old fixtures expect different names/IDs or generated sentiment; inspect and adapt them before running. Never use weak demo passwords or fabricate completed analyses for real reviews.

```sql
SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES
WHERE TABLE_SCHEMA = 'reputation_os' ORDER BY TABLE_NAME;

SELECT id, outlet_id, rating, sentiment, topics, severity,
       risk_flags, risk_score, analysis_status, response_status
FROM reputation_os.reviews ORDER BY id DESC LIMIT 10;

SELECT analysis_status, COUNT(*) AS review_count
FROM reputation_os.reviews GROUP BY analysis_status;
```

Smoke test: register a test restaurant and outlet; submit a positive and a mixed review; check the stored intelligence and draft status; confirm drafts are not public; log in as that business and verify its filters, dashboard, evidence and cache. For recommendations, ensure at least five analysed reviews and at least 80% analysis coverage in the selected filters. Check that a second business cannot access the first business's private data. Confirm clinic/sensitive input is not sent to Gemini.

## Troubleshooting

| Error / symptom | Resolution |
|---|---|
| Unknown database (1049) | Start MySQL and run setup with an account authorized to create the database. |
| Access denied (1045/1044) | Verify configured credentials, host and privileges. |
| Generated column error (3105) | Check that `sentiment` is writable; follow migration notes. |
| Unknown column ai_sentiment (1054) | Remove stale references to `ai_sentiment` from Python SQL; the latest schema uses `sentiment`. |
| FK creation error (e.g. 3780) | Compare parent/child key types and signedness in existing tables; do not drop existing tables. |
| Recommendation unavailable | Verify coverage, topic JSON, Gemini settings and recommendation cache schema. |
| Review saved but analysis failed | Verify API/model access, schema validation and DB update; retry through an approved analysis workflow. |

## Privacy, security and production readiness

- Keep automatic publication off until moderation and business approval are implemented. Generated text and ratings alone are not publication authorization.
- Keep clinic and sensitive feedback private; do not send raw clinic review text to Gemini. The basic regex is not comprehensive PII detection. Skipped or failed reviews require separate handling.
- Review provider data-processing terms, retention, consent and tenant isolation before using real customer information. Scores and flags represent estimated concerns, not verified incidents.
- Parameterize all SQL. The original registration code supplied for review used interpolated email SQL and separate inserts; ensure these are corrected (parameterized email lookup and atomic registration) before production.
- Do not expose credentials or customer text in logs. Add rate limiting, proper operational monitoring, secure authentication/session management, backups and a vetted retention policy before rollout.

## Validation of this package

The setup script was syntax-checked and its CLI and schema checks tested with simulated metadata. It was not run against a live MySQL server or the user's local project. No credentials, production data, demo accounts or application source files are included in this package. Review the inferred parent/cache definitions against the actual database if upgrading rather than installing fresh.
