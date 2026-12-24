# Chilling with Chai — Workspace & Deployment Guide

This file is automatically discovered by Antigravity in every conversation for this repository.

## Production Deployment (`chillinwithchai.fun`)

- **Live Domain:** `https://chillinwithchai.fun`
- **Cloud Run Service:** `great-minds`
- **GCP Project:** `great-minds-party-8472`
- **Region:** `us-central1`
- **Cloud Run Direct URL:** `https://great-minds-357576762111.us-central1.run.app`
- **Persistent Data Bucket:** `gs://great-minds-party-8472-data/` (mounted to `ARCADE_DATA_DIR`, stores `arcade.json` and `deep_orbit_verified.json`)
- **macOS `gcloud` Python Override:** Always set `CLOUDSDK_PYTHON=/opt/homebrew/bin/python3.13` because macOS system Python 3.9 is unsupported by `gcloud`.

### Deploy Command (Cloud Run)

Run tests first (`python3 -m unittest discover -s tests -v`), then deploy from the repository root:

```bash
CLOUDSDK_PYTHON=/opt/homebrew/bin/python3.13 gcloud run deploy great-minds --source . --region us-central1 --project great-minds-party-8472 --quiet
```

- On container startup, `server/store.py` automatically seeds any newly added built-in games (and syncs upgraded built-in decks) into the mounted `arcade.json` without overwriting existing user/creator games.
- To verify after deployment:

```bash
curl -s "https://chillinwithchai.fun/api/arcade/games" | python3 -m json.tool | head -n 40
```

## GitHub Repository

- **Remote (`origin`):** `git@github.com:sivaedupuganti/chilling-with-chai.git`
- **Default Branch:** `main`
- Never commit local runtime files (`data/arcade.json`, `data/deep_orbit_verified.json`, `.env`, `.env.local`).

## Local Development & Tests

```bash
python3 -m unittest discover -s tests -v
python3 server/app.py
```
