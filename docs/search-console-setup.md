# Google Search Console integration

`scripts/gsc_sync.py` pulls Search Console data for sudogrep.in through the official
Search Console API and writes an analysis report. Data and keys stay on your machine:
`.secrets/` and `.gsc-data/` are git-ignored because this repository is public.

## One-time setup (about 10 minutes)

### 1. Create a Google Cloud project and enable the API
1. Open https://console.cloud.google.com/ and create a project (e.g. `sudogrep-seo`).
2. Go to **APIs & Services → Library**, search **Google Search Console API**, click **Enable**.

### 2. Create a service account and key
1. **IAM & Admin → Service Accounts → Create service account** (name: `gsc-reader`). No roles are needed.
2. Open the account → **Keys → Add key → Create new key → JSON**. A `.json` file downloads.
3. Move it into this repo as `.secrets/gsc-service-account.json`:
   ```bash
   mkdir -p .secrets && mv ~/Downloads/<downloaded-key>.json .secrets/gsc-service-account.json
   chmod 600 .secrets/gsc-service-account.json
   ```
4. Note the `client_email` inside the file (`gsc-reader@<project>.iam.gserviceaccount.com`).

> If your organisation blocks service-account key creation (policy
> `iam.disableServiceAccountKeyCreation`), ask for an exception for this project.

### 3. Give the service account access in Search Console
1. Open https://search.google.com/search-console and select the sudogrep.in property.
2. **Settings → Users and permissions → Add user**.
3. Paste the `client_email`, permission **Restricted** (read-only is enough), **Add**.

### 4. Install dependencies
```bash
python3 -m venv .venv
.venv/bin/pip install -r scripts/requirements-gsc.txt
```

### 5. Confirm the property name
```bash
.venv/bin/python scripts/gsc_sync.py --list-sites
```
- If it prints `sc-domain:sudogrep.in`, add `GSC_PROPERTY=sc-domain:sudogrep.in` to `.env`.
- If it prints `https://sudogrep.in/`, the default works.

## Running

```bash
.venv/bin/python scripts/gsc_sync.py               # fetch + analyse
.venv/bin/python scripts/gsc_sync.py --report-only # re-analyse the latest snapshot
```

Outputs (private, git-ignored):
- `.gsc-data/snapshot-YYYY-MM-DD.json` — raw data
- `.gsc-data/report.md` — the analysis

## What the report contains
- Clicks, impressions, CTR, position: last 7 / 28 / 90 days vs the previous period
- Top pages and queries
- High-impression, low-CTR pages (title/description rewrite candidates)
- Striking-distance queries at positions 5–20
- Queries gaining and losing impressions, pages losing clicks
- Device, country, search appearance, monthly trend (16 months)

## Data caveats
- Search Console data lags 2–3 days; the report window ends 3 days ago.
- Anonymized queries are excluded from query rows, so query totals are lower than site totals.
- New sites or pages may show little or no data for several weeks.
