# VektorDeckData — public repository (data hosting only)

**This repository is PUBLIC.** Anyone on the internet can read everything in it, including its full history.

## Purpose
- It exists only to host processed aeronautical data files (as GitHub releases) that a mobile app downloads.
- It contains only: the small data-processing scripts in `tools/` and the GitHub Actions workflows in `.github/workflows/` that download an official public source (FAA, NASA), convert it, and publish the result as a release.

## Rules
- **Never commit application source code** (no Swift, no UI, no app logic) to this repo.
- **Never commit secrets**: no tokens, passwords, API keys, credentials, certificates, signing material, or private URLs. Workflows use only the built-in `github.token`.
- **Never commit personal or account information.**
- Only public, redistributable data sources belong here. Don't add data that isn't licensed for public redistribution.
- Keep scripts limited to data processing. Don't add tooling that belongs to an app or product.
- Don't mention private projects, private repositories, or unreleased work in code, comments, commit messages, release notes, or docs — everything here is world-readable.
- Before committing, check the diff for anything that shouldn't be public.

## Layout
- `tools/*_build.py` — one script per data set (download official source → compact files).
- `.github/workflows/*.yml` — one workflow per data set, publishing to a release tag (`nasr-latest`, `aero-latest`, `dof-latest`, `terrain-ne`, `apd-geo`, `iap-mins`).
- Changing an output file format is a breaking change for the consumers of these files; do it deliberately.
