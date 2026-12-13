# overcomerpoolcue

A React + TypeScript SPA for [overcomerpoolcue.com](https://overcomerpoolcue.com) — a pool cue e-commerce site. Built with Vite, Tailwind CSS, and served via nginx inside Docker.

---

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 18 + TypeScript + Vite 8 + React Router 7 + Tailwind CSS 3 |
| Backend API | FastAPI + SQLAlchemy async + PostgreSQL 15 (Python 3.13, non-root) |
| Article Generator | Python 3.13 + Ollama Cloud LLM + auto-moderator + Unsplash |
| Serving | nginx (port 8432, security headers/CSP in `nginx-security-headers.conf`) + Cloudflare Tunnel |
| Orchestration | Docker Compose |

---

## SEO Blog / Article Generation System

### Overview

An automated article generation pipeline publishes SEO-optimized blog posts about pool and billiards to the site on a configurable schedule. Articles are written by Ollama Cloud (with multi-key fallback), checked by an auto-moderator before they go live, paired with Unsplash photos, and attributed to randomly generated human author profiles. At least one article is published every `ARTICLE_INTERVAL_HOURS` (24 by default).

### What was added

- **`backend/`** — FastAPI service exposing `/api/blog` (paginated list) and `/api/blog/{slug}` (single post). Auto-creates PostgreSQL tables on startup. Uses `bcrypt` directly for password hashing (passlib is incompatible with bcrypt ≥ 4.0).
- **`backend/scripts/fullarticlegen.py`** — Article generation pipeline (~500 lines):
  - Rotates across 8 categories (pool tips, cue technique, success stories, rules and game variants, equipment, practice drills, mental game, history and culture), picking the category that has gone longest without an article
  - Never repeats a topic: titles already in the database (or too similar to one) are skipped; when a category's list runs out, or 15% of the time, the LLM suggests a fresh topic that avoids every existing title
  - Generates 1500+ word Markdown articles with SEO meta description and slug
  - LLM fallback chain: `OLLAMA_API_KEY` → `OLLAMA_API_KEY2` → `OLLAMA_API_KEY3` → `LLM_ENDPOINT` (see `backend/llm.py`)
  - Every draft goes through the auto-moderator; a rejected draft is rewritten with the moderator's notes (up to 3 drafts). If all are rejected, the last one is saved unpublished for review and the run is retried an hour later
  - Schedules from the database: publishes whenever the newest published article is older than the interval, so restarts neither skip a day nor double-post
  - 20% of articles include a natural product mention linking to overcomerpoolcue.com
  - Fetches a relevant Unsplash photo based on keywords extracted from the article title
  - Assigns a randomly generated human author (60% female / 40% male, age 28–45, pool-related occupation)
- **`backend/moderator.py`** — Auto-moderator. Rule checks first (length, headings, profanity, spam phrases, links to other sites, leftover prompt text, repeated sentences, on-topic), then an LLM review that returns a JSON verdict. Fails closed: if the review can't run, the article is not published.
- **`backend/scripts/moderate_posts.py`** — Runs the moderator over articles already published; dry run by default, `--apply` unpublishes failures (nothing is deleted)
- **`src/pages/Blog.tsx`** — Paginated blog listing page with category filter and article cards
- **`src/pages/BlogPost.tsx`** — Individual article page with Markdown rendering (`react-markdown`), SEO meta tags, author bio card
- **`src/components/Navbar.tsx`** — Added "Blog" nav link; switched to React Router `<Link>` for all nav items
- **`nginx.conf`** — Added `/api/` proxy block forwarding to the backend container
- **`tailwind.config.ts`** — Enabled `@tailwindcss/typography` plugin for Markdown prose styling

### Services (Docker Compose)

| Container | Purpose |
|---|---|
| `overcomer-db` | PostgreSQL 15 — stores users, profiles, blog posts |
| `overcomer-backend` | FastAPI on port 8000 (internal) |
| `overcomer-article-gen` | Runs `fullarticlegen.py`; publishes a moderated article at least every 24 hours |
| `overcomer-poolcue` | nginx serving the React SPA on port 8432 |
| `overcomer-tunnel` | Cloudflare tunnel — exposes the site publicly |

### Monitoring Logs

```bash
# Follow the article generator live (pipeline takes 15–60s per article)
docker logs -f overcomer-article-gen

# Show last 50 lines
docker logs --tail 50 overcomer-article-gen

# Show logs with timestamps
docker logs -t overcomer-article-gen

# Follow all overcomer services at once
docker compose logs -f

# Check backend API logs
docker logs -f overcomer-backend
```

### Running a Test Article Immediately

```bash
# Generate and moderate one article, print it, write nothing to the database
docker compose exec article_generator python -u scripts/fullarticlegen.py --dry-run

# Publish one article now (goes live)
docker compose exec article_generator python -u scripts/fullarticlegen.py --test
```

### Moderating Existing Articles

```bash
# Report which published articles fail the rule checks (changes nothing)
docker compose exec article_generator python -u scripts/moderate_posts.py

# Add the LLM review, then unpublish failures once you've read the report
docker compose exec article_generator python -u scripts/moderate_posts.py --llm
docker compose exec article_generator python -u scripts/moderate_posts.py --llm --apply
```

### Verify Articles via API

```bash
# The backend is internal-only; reach it through nginx
# List all published posts
curl http://localhost:8432/api/blog

# Get a specific post by slug
curl http://localhost:8432/api/blog/<slug>
```

### Key Environment Variables (`.env`)

| Variable | Purpose |
|---|---|
| `OLLAMA_API_KEY` / `OLLAMA_API_KEY2` / `OLLAMA_API_KEY3` | Ollama Cloud keys (tried in order) |
| `OLLAMA_MODEL` | Ollama model for writing and moderation (default `gemma4:31b`) |
| `LLM_PROVIDER` | `ollama` (default) or `local`/`custom` to try `LLM_ENDPOINT` first |
| `LLM_ENDPOINT` | Fallback HTTP LLM endpoint if all Ollama keys fail |
| `UNSPLASH_ACCESS_KEY` | Unsplash API key for article cover photos |
| `ARTICLE_INTERVAL_HOURS` | Most hours allowed between published articles (default 24) |
| `ARTICLE_BOT_USERNAME` / `ARTICLE_BOT_PASSWORD` | Internal account used to publish articles |
| `DATABASE_URL` | Async PostgreSQL connection string |

See `.env.example` for the full list. Each Compose service receives only the variables it needs.

---

## Development

All dependencies are installed inside Docker containers — nothing needs to be installed on the host.

```bash
# Start all services
docker compose up -d

# Rebuild after code changes
docker compose build web && docker compose up -d --no-deps web
docker compose build backend && docker compose up -d --no-deps backend

# Stop everything
docker compose down
```