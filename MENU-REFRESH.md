# Automatic current and future menus

This is a one-time setup under **dlim3**, the account running the existing web service.
It adds a separate systemd user timer. Web workers do not run a scheduler, and scheduled
database refreshes do **not** require restarting Django.

## Why chocolate milk appeared twice

The supplied SQLite database contains two `1% Chocolate Milk` records:

| Dish ID | Nutrislice food ID | Source recipe identifier | Location |
|---|---|---|---|
| 74 | 2265923 | NDH.0502922 | North Dining Hall |
| 516 | 2326880 | SDH.0502922 | South Dining Hall |

Their displayed ingredients, serving size, nutrients, and dietary labels match. The raw
source objects differ in IDs, digest, and a sizing flag. This is source duplication by
location, rather than a repeated import. The archive also preserves food versions, so
source metadata changes can create additional visually identical entries.

Browse Dishes now keeps North and South separate, with titles such as **North · 1%
Chocolate Milk** and **South · 1% Chocolate Milk**. Matching ingredients/nutrition do
not imply the halls prepare or serve food identically. Only equivalent metadata revisions
of the **same source food within the same hall** are grouped before counting/pagination.
Different source foods, portions, nutrients, and allergens remain distinct.

Hall prefixes are display titles, not changes to stored food names or primary keys.
The source dish/review IDs and separate hall ratings remain intact, including in detail
pages, review titles, autocomplete, and recommendations. No schema migration is needed.
Later, a recipe family could provide an expandable North/South choice and shared taste
signals for recommendations while preserving hall-specific preparation feedback.

## Refresh behavior

- Daily at **06:30, 12:30, and 18:30 America/Indiana/Indianapolis**.
- Rechecks today through **56 days ahead**, for both halls and all four meal periods.
  Only dates Nutrislice actually publishes become available. The horizon is configurable
  up to 90 days; it cannot expose unpublished menus.
- Requests are paced, with bounded retries. The complete window is fetched and validated
  before the database transaction starts.
- A successful refresh replaces menu appearances in the requested window, including
  removals/changes. It never deletes Dish versions or reviews.
- Missing/unpublished days preserve existing menus. Explicit published empty days can
  clear an existing meal. Empty future placeholders do not create fake available dates.
- Download/parse failures preserve old menus; database failures roll back the update.
  A lock prevents overlapping refresh commands in the same checkout.
- `Persistent=true` catches missed scheduled work when the user timer resumes.
- The menu page defaults to today's published menu, with a dated archive fallback. Future
  data no longer makes it jump to the farthest date. The available range is displayed;
  metadata refreshes after five minutes when the app next loads a menu page.
- Recommendations use the same default date, rather than the farthest future menu.

The live refresh is separate from `download_history.py`, the append-only CSV archive
collector. Extending that archive alone would not revisit previously fetched future
dates or remove menu items that changed. The advanced recommendation algorithm is unchanged.

## One-time installation

1. Pull this branch into the **existing working deployment**. No schema migrations or
   CSV reimport are needed. Keep the existing database and Python environment.

2. Build the frontend once, or deploy the included rebuilt `frontend/dist`:

   ```sh
   cd /var/www/html/cse30246/forkcast/frontend
   npm ci
   npm run build
   ```

3. From the backend directory, use the **web service's Python executable** to install the
   timer. `.venv/bin/python` below is an example; substitute the real environment path:

   ```sh
   cd /var/www/html/cse30246/forkcast/forkcast
   .venv/bin/python manage.py install_menu_refresh --enable
   systemctl --user start forkcast-menu-refresh.service
   ```

   The installer discovers the current Python/backend paths, writes the two units under
   `~/.config/systemd/user/`, reloads the user manager, and enables the timer. It pins the
   job to the SQLite file selected for this invocation, so install with the web app's
   actual `SQLITE_PATH` configuration.

   The default persistent configuration is `forkcast/.env`. If the web service uses an
   external settings file, select that same file when installing:

   ```sh
   FORKCAST_ENV_FILE=/absolute/private/path/forkcast.env \
     .venv/bin/python manage.py install_menu_refresh --enable
   ```

   The timer references that file instead of copying secrets into units. The file must
   contain persistent app settings; shell-only exported secrets do not carry over into
   jobs. The installer refuses to proceed without an existing environment file.

4. Restart the **existing web service** once to load the API changes. If its name is
   `forkcast.service`:

   ```sh
   systemctl --user restart forkcast.service
   ```

   Use its actual name if different. Afterwards, refreshes update menus without web
   restarts. No database migration, reset, or account re-creation is necessary.

5. Verify once:

   ```sh
   loginctl show-user "$(id -un)" -p Linger
   systemctl --user list-timers forkcast-menu-refresh.timer --all
   systemctl --user status forkcast-menu-refresh.service --no-pager
   journalctl --user -u forkcast-menu-refresh.service -n 30 --no-pager
   ```

   The deploying account needs `Linger=yes` to continue after logout. The refresh service
   is `Type=oneshot`: **inactive after a successful run is normal**. Look for
   `status=0/SUCCESS` and the next timer activation. A source outage should show a failed
   refresh while the web app keeps its previous menus.

## Optional controls

Morning-only at 07:00, with four weeks of lookahead:

```sh
.venv/bin/python manage.py install_menu_refresh --hours 7 --minute 0 --days-ahead 28 --enable
```

Manual refresh using the installed configuration:

```sh
systemctl --user start forkcast-menu-refresh.service
```

Preview the source without writing menu data:

```sh
.venv/bin/python manage.py refresh_menus --days-ahead 14 --dry-run
```

The refresh starts today and leaves older menus alone. For deliberate backfills, provide
`--start-date YYYY-MM-DD`. Do not rerun the CSV importer after live refreshes to restore
obsolete appearances from an older snapshot.

To stop scheduled refreshes while retaining the app and stored data:

```sh
systemctl --user disable --now forkcast-menu-refresh.timer
```

Keep backups of the live database. This branch did not edit the checked-in SQLite file
or change db8. The timer must be installed on db8 to take effect.
