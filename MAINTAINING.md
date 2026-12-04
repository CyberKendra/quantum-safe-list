# Maintaining the list

## How an update flows

1. Someone (a maintainer, a pull request, or the hourly watch) commits a change to `feed.json`.
2. The **Build and publish** Action runs on that push. It validates the file, logs status changes to `data/changes.json`, sets a new `dataset_version` when the data changed, regenerates `README.md` and `CHANGELOG.md`, and publishes the website to GitHub Pages.
3. The Cyber Kendra WordPress plugin reads `https://raw.githubusercontent.com/CyberKendra/quantum-safe-list/main/feed.json` three times a day (or on **Fetch now**) and puts changes in its Review queue.
4. Every hour the Action also runs on a schedule to refresh "Latest from Cyber Kendra" from the site's RSS feed.

## Rules for automated updates

- Change only `feed.json` (and `data/extras.json` for related articles). Never edit generated files.
- Only change a status after reading the company's own page, or mark it `reported`.
- Update `verified` on every entry you checked, even if nothing changed. A date-only change goes live on the Cyber Kendra site without review.
- Use one commit per batch, with a message like `Update WhatsApp, Zoom (sources checked 2026-12-05)`.
- Don't remove entries; to take one down, add its slug to `removed`.

## Local build

```
python3 scripts/build.py --check      # validate only
python3 scripts/build.py              # rebuild README, CHANGELOG and _site/
python3 -m http.server -d _site 8000  # preview at http://localhost:8000
```
