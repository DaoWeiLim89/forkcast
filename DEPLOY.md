# Deploying the advanced-functions update (db8, dlim3's account)

This update adds the upgraded recommender (Advanced Function 1), Plates (Advanced Function 2),
photo uploads, and a menu-refresh log. It needs new Python packages and **database migrations**.
Nothing else about Apache changes: photos are served under `/app/api/media/`, which the
existing `/app/api/` proxy rule in `.htaccess` already covers.

Run everything as **dlim3**, from the deployed checkout (`/var/www/html/cse30246/forkcast`).
Below, `PY` means the web service's Python, for example `forkcast/.venv/bin/python`.

## 1. Back up and update

```sh
cd /var/www/html/cse30246/forkcast
cp forkcast/db.sqlite3 ~/forkcast-backup-$(date +%F).sqlite3   # or your SQLITE_PATH file
git pull
cd forkcast
$PY -m pip install -r requirements.txt        # adds Pillow and anthropic
$PY manage.py migrate                          # adds name_key, plates, correlations, refresh log
```

`migrate` fills the new dish-name column for existing dishes. It does not touch users, reviews,
or menus.

## 2. Demo data and recommender tables

```sh
$PY manage.py seed_synthetic          # 200 generated students with reviews, plates, saves (≈10 s)
$PY manage.py seed_synthetic --profiles recommendations/data/demo_profiles.json
                                      # 40 hand-written students, 1,017 reviews with comments
$PY manage.py rebuild_correlations    # only needed if you skip seeding
```

The two commands are independent: run either or both. The second file holds fictional profiles
in four groups (athletes, vegetarian/health, international/spicy, comfort food) with realistic
comments, which makes the Ratings & comments page look lived-in for the demo.

Simulated accounts have `is_synthetic = True` and cannot log in. Their reviews count half as
much as real ones and fade with age. Remove all of them with `seed_synthetic --clear`.

## 3. Optional: AI photo assist

Add `ANTHROPIC_API_KEY=...` to the same env file the service uses (`forkcast/.env` by default).
Without it, the "Fill in dishes from photo" button is simply hidden.

GIF search in reviews is also optional. Create a key at <https://developers.giphy.com/> and add
`GIPHY_API_KEY=...` to the same env file. Without it, the review form's "Search GIFs" button
returns "GIF search is not configured." `GIPHY_RATING` defaults to `pg-13`. Giphy quotas are
per-hour API requests: `GIPHY_CACHE_SECONDS` (default `3600`) caches repeated searches and
`GIPHY_HOURLY_BUDGET` (default `100`) caps upstream calls. The proxy uses a shared file cache
(`GIPHY_CACHE_DIR`, default `forkcast/.cache/giphy`), so the budget is counted across Gunicorn
workers.

## 4. Frontend and restart

```sh
cd ../frontend && npm ci && npm run build      # or keep the committed frontend/dist
systemctl --user restart forkcast.service      # use the real service name if different
```

## 5. Is the automatic menu refresh running?

The site now records every refresh. Open `/cse30246/forkcast/app/api/dining/metadata/` and look
at `last_successful_refresh`. The Menus page also says when menus were last refreshed. If it
says no refresh has run, or the date is old, check the timer:

```sh
systemctl --user list-timers forkcast-menu-refresh.timer --all
journalctl --user -u forkcast-menu-refresh.service -n 30 --no-pager
loginctl show-user "$(id -un)" -p Linger        # must be Linger=yes
```

If the timer is missing, reinstall it from `forkcast/` (details in [MENU-REFRESH.md](MENU-REFRESH.md)):

```sh
$PY manage.py install_menu_refresh --enable
systemctl --user start forkcast-menu-refresh.service   # one run now; it ends "inactive", which is normal
```

Then reload the metadata URL. `last_refresh.status` should be `ok`.
