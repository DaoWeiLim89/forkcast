# Forkcast

For systematic current/future menu updates, follow **[MENU-REFRESH.md](MENU-REFRESH.md)**.
One-time setup installs a separate user timer at 06:30, 12:30, and 18:30 Indianapolis time,
checking up to eight weeks ahead without restarting the web app after each pull.

Notre Dame dining menu archive and a student dining app in development. The current app uses SQLite and Django/Python, with a plain HTML frontend, minimal CSS, and vanilla JavaScript served by Vite.

The interface includes database-backed menus, dish search and nutrition details, preference surveys, reviews, suggestions, votes, and recommendations. Accounts use Django session authentication and CSRF protection. Guests can browse menus and reviews; saving preferences, reviewing dishes, suggesting dishes, and voting require sign-in.

Menus retain Nutrislice hall IDs, date/meal relationships, station IDs and names, menu-item IDs, food IDs, food-version IDs, source JSON, and source URLs. The UI groups imported menu items by station and opens dish information inside Forkcast. It starts with today's published menu (or a dated archive fallback) and displays the available range, including published future menus. Browse Dishes prefixes food titles with North/South and keeps their source records and ratings separate. Only equivalent metadata revisions of the same source food within one hall are grouped. There are no external Nutrislice menu redirects.

Students can create or update one review per dish version (an optional 1–5 rating, comment, and attachment URL) and delete their own reviews. Ratings and comments are stored together in `feedback_review`. Suggestions have their own table; each student may upvote or downvote each suggestion once, switch their vote, or remove it. Authors can edit and delete their suggestions.

Recommendations use the default menu date, stored ratings, survey dietary labels, and cuisine keyword matches. This is an initial recommendation implementation, not the planned time-weighted dish-correlation engine. Dietary filtering depends on source labels; students should inspect ingredients and allergens.

The session-authenticated `/api/survey/` endpoint supports GET (the current user's survey, or null), POST (create, with 409 if already submitted), and PUT (create or replace answers). The account response includes `has_completed_survey` to hide the completion prompt after submission. Other endpoints are `/api/dining/metadata/`, `/api/menus/`, `/api/dishes/`, `/api/dishes/<id>/`, `/api/reviews/`, `/api/suggestions/`, and `/api/recommendations/`. Review deletion, suggestion editing/deletion, and voting use item-specific paths defined in `forkcast/main/urls.py`.

To run the backend, use one terminal:

```sh
cd forkcast
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="local-development-only"
export DEBUG=True
python manage.py migrate
python manage.py import_dining
python manage.py runserver 8345
```

In a second terminal, run the frontend from the project root:

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1
```

Open the local URL Vite prints. Keep both terminals running. Vite forwards `/api` requests to Django at `127.0.0.1:8345`. The frontend starts from `frontend/index.html` and `frontend/src/plain.js`; it does not mount the earlier React screens. Verify the frontend build with `npm run build` from `frontend`. Run backend tests with `python manage.py test dining users feedback` from `forkcast`. The importer can be rerun without duplicating dishes, menus, or menu items.

- [Project proposal](project.html)
- [Development plan and proposed SQL schema](devplan.html)
- [Project review, October 28, 2026](REVIEW.md)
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
