# Contributing

Thanks for helping keep the list accurate. Readers act on it, so every change needs a source.

## Quickest way: open an issue

Use **[Status changed](../../issues/new?template=update-entry.yml)** or **[Add a product](../../issues/new?template=add-entry.yml)** and paste a link to the company's own announcement, documentation or changelog. A maintainer checks it and updates the data, usually within a day.

## Pull requests

1. Edit **`feed.json` only**. `README.md`, `CHANGELOG.md` and the website are rebuilt automatically from it.
2. Keep the record format in [`feed.schema.json`](feed.schema.json). Unknown fields are rejected, because the same file feeds the Cyber Kendra website.
3. For every entry you touch:
   - set `verified` to today's date (`YYYY-MM-DD`);
   - add the source to `sources` with `title`, `url`, `publisher`, `date` and `first_party` (`true` only if the company itself published it);
   - write `summary` as one or two plain sentences that start with the answer ("Yes, …", "Partly: …", "Not yet: …").
4. Run `python3 scripts/build.py --check` before you open the pull request. The same check runs on GitHub.

## Status values

| Value | Use it when |
|---|---|
| `on` | On for everyone by default |
| `optin` | Supported, but a setting, upgrade or admin step is needed |
| `partial` | Only some products, platforms or connections |
| `announced` | Official plan, not available yet. Put the plan date in `target` |
| `reported` | Claimed by press or others, not confirmed by the company |
| `none` | Still classical, no plan found |
| `unknown` | Nothing published either way |

Each entry has three parts: `transport` (connections / key exchange), `auth` (signatures, logins, keys) and `certs` (post-quantum certificates). The headline uses `lead` if set, otherwise `auth` for crypto networks and `transport` for everything else.

## Extra data

Related Cyber Kendra articles and extra search words go in [`data/extras.json`](data/extras.json), keyed by slug.

## What not to send

Rumours without a link, marketing pages that only say "quantum-ready" with no detail, and private or embargoed information.
