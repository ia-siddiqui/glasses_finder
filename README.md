# Glasses Finder

Find glasses frames by gender, lens width and bridge width across UK retailers.

A Python scraper collects frame sizes on a schedule and publishes static JSON. A Next.js static site downloads that JSON and filters it in the browser, so searches need no server.

> **Status:** not deployed. Only retailers marked `approved` in `backend/config/retailers.yaml` can appear on a public site. The rest are for private use until their terms have been reviewed or they give permission.

## Retailers in v1

Asda Opticians, Vision Express, Direct Sight, Glasses2You, Perfect Glasses and Feel Good Contacts.

Vision Express, Direct Sight and Feel Good Contacts are approved for publishing. Asda Opticians, Glasses2You and Perfect Glasses are not.

SelectSpecs and Scrivens are approved too, but stay switched off because their sites block the scraper. They need to let it through or supply a product feed first.

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | Python scraper, data models, catalogue builder and tests |
| `frontend/` | Next.js static site and its tests |
| `contracts/` | JSON schemas shared by the backend and frontend |
| `.github/workflows/` | CI and scheduled scraping |
| `websites/` | Ignored full saved pages, kept as local reference only |

## Backend setup

Python 3.13 or later is required. Dependencies install into a project virtual environment at `backend/.venv`.

```bash
cd backend
python -m venv .venv
```

Activate it in PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Or in Git Bash, macOS or Linux:

```bash
source .venv/Scripts/activate   # Windows Git Bash
source .venv/bin/activate       # macOS or Linux
```

Then install and check:

```bash
python -m pip install -e ".[dev]"
ruff check .
ruff format --check .
mypy
glasses-finder schemas --check
pytest --cov
```

The catalogue format is defined by the models in `backend/src/glasses_finder/models.py`. After changing them, run `glasses-finder schemas` to regenerate `contracts/`.

Retailer settings are in `backend/config/retailers.yaml`. To check that each retailer accepts the scraper, run `glasses-finder probe`. It makes real requests: `robots.txt` and one page per retailer. The "Access probe" workflow runs the same check from GitHub's servers.

To scrape one retailer into a local folder:

```bash
glasses-finder crawl --retailer asda --data data --limit 25
```

`--limit` caps the number of product pages read. Without it, the retailer's normal daily amount is read. Git ignores `backend/data/`, and scraped data must never be committed to this repository. The command prints counts and failure reasons only.

To check the scraped data and build the website's catalogue:

```bash
glasses-finder publish --data data --include-prototypes
```

Each retailer's latest run must pass the checks in `backend/src/glasses_finder/publish/quality.py`. If it fails, the frames accepted earlier are used until they are too old. Use `--accept-drop asda` to confirm that a fall of over 20% in a retailer's frames is genuine.

`--include-prototypes` is for private use only and writes to `data/catalogue-private/`. Without it, only retailers marked `approved` in `retailers.yaml` are included, and the result goes to `data/catalogue/`.

Each retailer has its own file in `backend/src/glasses_finder/retailers/`. Shared work such as delays, retries and scheduling is in `crawl/`.

Tests block outbound network access. Manual live checks are marked `live` and run only with `pytest -m live`.

If a retailer blocks a run, later runs do not contact it again. Use `--retry-blocked` only with a good reason to expect a different answer, such as the retailer confirming that it now lets the scraper through.

### Daily scraping on GitHub

The "Scrape" workflow runs every day and saves to a separate private repository. It stays off until it is set up:

1. Create a **private** repository named `glasses_finder_data`, with a README so that it has a `main` branch.
2. Outside this repository, create a key pair with `ssh-keygen -t ed25519 -f data_key`. Press Enter twice for no passphrase.
3. In the private repository, go to Settings > Deploy keys, add the contents of `data_key.pub` and allow write access.
4. In this repository, go to Settings > Secrets and variables > Actions. Add the contents of `data_key` as a secret named `DATA_DEPLOY_KEY`.
5. On the Variables tab, add `DATA_REPOSITORY` with the private repository as `owner/glasses_finder_data`.
6. Delete both key files.

To start small, run the workflow by hand with a limit of 25, then 100 on another day.

## Frontend setup

Node.js 22 or later is required.

```bash
cd frontend
npm install
npm run lint
npm run types:check
npm run typecheck
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

To search real frames locally, build a private catalogue in `backend/` with `glasses-finder publish --data data --include-prototypes`, then:

```bash
npm run data      # copies the private catalogue into public/data, which Git ignores
npm run dev
```

`npm run types` regenerates `src/lib/generated-types.ts` after the files in `contracts/` change.

`npm run build` writes the static site to `frontend/out/`. Run `npm run preview` to serve it locally.
