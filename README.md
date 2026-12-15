# Glasses Finder

Find glasses frames by gender, lens width and bridge width across UK retailers. A Python scraper collects frame sizes and builds a catalogue, and a Next.js static site searches it in the browser.

## Scraper

Requires Python 3.13 or later.

```bash
cd backend
python -m pip install -e .
glasses-finder crawl --retailer asda --data data
glasses-finder publish --data data --include-prototypes
```

## Website

Requires Node.js 22 or later.

```bash
cd frontend
npm install
npm run data
npm run dev
```
