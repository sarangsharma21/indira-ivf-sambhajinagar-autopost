# Indira IVF Chhatrapati Sambhajinagar — 3-Day Social Auto-Poster

Automated GitHub Actions pipeline that publishes the 50 educational posts (`posts_50/` + `posts_ready/` + `queue.json`) with bilingual English & Marathi captions and hashtags to both:

- **Facebook Page:** Indira IVF Chhatrapati Sambhajinagar
- **Instagram Business Account:** `@indiraivfchhsambhajinagar`

## Schedule

- Runs daily at **10:00 AM IST** (`04:30 UTC`) via GitHub Actions.
- Enforces an exact **every 3 days** cadence using `published_at` timestamps in `queue.json` (1 post published -> next post published 3 days later).
- Can also be triggered manually via **Actions → Indira IVF 3-Day FB & IG Auto-Poster → Run workflow** (`dry_run`, `force`, `post_id`, `platform`).

## Required GitHub Repository Secrets

| Secret Name | Description |
|---|---|
| `FB_PAGE_ID` | Facebook Page ID (`104937180900392`) |
| `FB_PAGE_ACCESS_TOKEN` | Long-lived / never-expiring Facebook Page Access Token |
| `IG_USER_ID` | Linked Instagram Business Account ID (`17841480028581125`) |
| `IG_ACCESS_TOKEN` | *(Optional)* Dedicated Instagram access token; defaults to `FB_PAGE_ACCESS_TOKEN` if omitted |

## Local Commands

```bash
# Rebuild posts_ready/*.jpg and queue.json from posts_50/captions_and_hashtags.md
python scripts/build_queue.py

# Dry-run validation
python scripts/autopost.py --dry-run
```
