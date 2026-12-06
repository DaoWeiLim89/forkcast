# Forkcast

To deploy the advanced-functions update on db8, follow **[DEPLOY.md](DEPLOY.md)**.
For systematic current/future menu updates, follow **[MENU-REFRESH.md](MENU-REFRESH.md)**.
One-time setup installs a separate user timer at 06:30, 12:30, and 18:30 Indianapolis time,
checking up to eight weeks ahead without restarting the web app after each pull.

Notre Dame dining menu archive and a student dining app in development. The current app uses SQLite and Django/Python, with a plain HTML frontend, minimal CSS, and vanilla JavaScript served by Vite.

The interface includes database-backed menus, dish search and nutrition details, preference surveys, reviews, suggestions, votes, and recommendations. Accounts use Django session authentication and CSRF protection. Guests can browse menus and reviews; saving preferences, reviewing dishes, suggesting dishes, and voting require sign-in.

Menus retain Nutrislice hall IDs, date/meal relationships, station IDs and names, menu-item IDs, food IDs, food-version IDs, source JSON, and source URLs. The UI groups imported menu items by station and opens dish information inside Forkcast. It starts with today's published menu (or a dated archive fallback) and displays the available range, including published future menus. Browse Dishes prefixes food titles with North/South and keeps their source records and ratings separate. Only equivalent metadata revisions of the same source food within one hall are grouped. There are no external Nutrislice menu redirects.

Students can create or update one review per dish version (an optional 1–5 rating, comment, and attachment URL) and delete their own reviews. Ratings and comments are stored together in `feedback_review`. The review form can also search Giphy and attach the chosen GIF; it renders Giphy's official JS Grid (`@giphy/js-components`) backed by `@giphy/js-fetch-api`, pointed at our `/api/giphy/v1/` proxy, so the key never reaches the bundle. Suggestions have their own table; each student may upvote or downvote each suggestion once, switch their vote, or remove it. Authors can edit and delete their suggestions.

**Advanced Function 1: recommendations** (`forkcast/recommendations/`). Each dish on the chosen menu gets a predicted star rating that blends three signals. The first is the dish's average rating adjusted by the student's survey. The second is correlations with dishes the student rated, stored as running sums in `DishCorrelation` and updated on every review change. The third is students with similar ratings. A student's own ratings count more as they rate more: ratings ÷ (ratings + 5). Reviews lose half their weight every 60 days, and simulated reviews start at half weight (`RECOMMENDER` in settings). Allergies, diets, and disliked ingredients are hard filters. `engine.py` explains the math.

**Advanced Function 2: plates** (`forkcast/plates/`). A plate is the dishes one student took at one meal, with servings, an optional photo, a caption, and a meal rating. Nutrition is totaled in SQL from Nutrislice data. "When can I eat this again?" finds menus containing every dish on the plate (a relational-division query) and otherwise forecasts from the menu's repeat cycle (`forecast.py`). Students can save plates, and saved plates show their next date on the home page. The optional photo assist (`ai.py`) needs `ANTHROPIC_API_KEY` and only pre-fills dishes from that meal's menu.

Useful commands, run from `forkcast/`:

- `seed_synthetic [--students 200 | --profiles file.json | --clear]` creates or removes simulated students (`is_synthetic`). The JSON format for hand-written profiles is documented in the command; `recommendations/data/demo_profiles.json` has 40 ready-made profiles.
- `rebuild_correlations` recomputes the stored dish-pair sums. Run it after changing `RECOMMENDER` settings or bulk-editing reviews.
- `evaluate_recommendations` hides 20% of ratings and reports prediction error and top-10 hit rate against baselines.
- `backtest_forecast` replays menu history to measure the "next time it's served" forecast.

The session-authenticated `/api/survey/` endpoint supports GET (the current user's survey, or null), POST (create, with 409 if already submitted), and PUT (create or replace answers). The account response includes `has_completed_survey` to hide the completion prompt after submission. Other endpoints are `/api/dining/metadata/` (includes `last_refresh`, so anyone can check whether the scheduled refresh is running), `/api/menus/`, `/api/dishes/`, `/api/dishes/<id>/`, `/api/reviews/`, `/api/suggestions/`, `/api/giphy/v1/gifs/search/` (Giphy SDK proxy), `/api/recommendations/` (`?date=&hall=&meal=&limit=`), `/api/plates/` (GET filters: `mine`, `saved`, `menu`, `dish`, `sort=popular`; POST is multipart), `/api/plates/<id>/`, `/api/plates/<id>/save/`, `/api/plates/<id>/availability/`, `/api/plates/watchlist/`, and `/api/plates/analyze-photo/`. Review deletion, suggestion editing/deletion, and voting use item-specific paths defined in `forkcast/main/urls.py`.

To run the backend, use one terminal:

```sh
cd forkcast
python3 -m venv .venv          # Django 6.1 needs Python 3.12+
source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="local-development-only"
export DEBUG=True
python manage.py migrate
python manage.py import_dining
python manage.py seed_synthetic   # optional demo data for recommendations and plates
python manage.py runserver 8345
```

In a second terminal, run the frontend from the project root:

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open the local URL Vite prints. Keep both terminals running. Vite forwards `/api` requests to Django at `127.0.0.1:8345`. The frontend starts from `frontend/index.html` and `frontend/src/plain.js`; it does not mount the earlier React screens. Verify the frontend build with `npm run build` from `frontend`. Run backend tests with `python manage.py test dining users feedback recommendations plates` from `forkcast`. To try changes without migrating the committed `db.sqlite3`, copy it and set `SQLITE_PATH` to the copy. The importer can be rerun without duplicating dishes, menus, or menu items.

- [Project proposal](project.html)
- [Development plan and proposed SQL schema](devplan.html)
- [Project review, October 28, 2026 (archived)](docs/archive/REVIEW-2026-10-28.md)
- [Menu archive and data dictionary](nutrislice-demo/output/history/README.md)
- [Archive coverage and counts](nutrislice-demo/output/history/summary.json)

From this directory, extend the existing archive through today in South Bend:

```sh
python3 nutrislice-demo/download_history.py
```

To choose an explicit cutoff:

```sh
python3 nutrislice-demo/download_history.py --end-date 2026-10-28
```

The collector preserves exported dates and food versions, downloads newly requested days for both dining halls and all four meal types, and checks complete daily coverage before updating the exports. Newly requested weeks are fetched again even when cached, since previously unpublished days may now be available. Repeating the same cutoff makes no changes; this command extends a historical snapshot rather than revising previously exported menus.

Run the collector's regression tests:

```sh
cd nutrislice-demo
python3 -m unittest -v test_download_history.py
```
