// Plates (Advanced Function 2): build and post a plate, browse plates, save them, and see
// when a plate can be eaten again. Also the home-page watch list and the My activity page.
import {api, apiForm} from './api/data.js';
import {href} from './base.js';

const $ = selector => document.querySelector(selector);
const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const empty = text => `<p class="empty">${escape(text)}</p>`;
const SERVINGS = [0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4];
const MACROS = [['calories', 'cal', ''], ['g_protein', 'protein', 'g'], ['g_carbs', 'carbs', 'g'], ['g_fat', 'fat', 'g']];
// Stations that are mostly components (open by default only for entrée stations).
const STAPLE = /salad bar|condiment|topping|cereal|coffee|tea\b|milk|fountain|juice|spread|dressing|bread|bagel|fruit|yogurt|drink|batter|myo|omelette|deli|oatmeal|soft serve|gluten free|other food|protein bar|pastr|toasting|broth|omelet/i;

export function formatDate(iso) {
  return new Intl.DateTimeFormat('en-US', {weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC'}).format(new Date(`${iso}T12:00:00Z`));
}

export function forecastText(forecast) {
  if (!forecast) return '';
  if (forecast.status === 'not_enough_history') return `Not enough history to forecast yet (seen ${forecast.times_seen} time${forecast.times_seen === 1 ? '' : 's'}).`;
  if (forecast.status === 'no_pattern') return 'No regular pattern in past menus.';
  const cycle = forecast.cycle_days === 1 ? 'served almost daily' : `usually returns every ${forecast.cycle_days} days`;
  const missed = forecast.missed_cycles ? ` It skipped ${forecast.missed_cycles} expected cycle${forecast.missed_cycles === 1 ? '' : 's'}, so this is less certain.` : '';
  return `Expected around ${formatDate(forecast.expected_date)} (${forecast.label} confidence): ${cycle}, based on ${forecast.times_seen} past dates.${missed}`;
}

export function createPlates({getUser, requireLogin, report}) {
  let meta = null, builderMenu = null, tab = 'recent', feedOffset = 0;
  let builderVersion = 0, feedVersion = 0, sideVersion = 0;
  const selected = new Map(); // dish id → {dish, servings}

  async function metadata() {
    if (!meta) meta = await api('dining/metadata/');
    return meta;
  }

  // ---------- Builder ----------
  async function setupBuilder() {
    const data = await metadata();
    const params = new URLSearchParams(location.search);
    const hall = $('#plate-hall');
    if (!hall.options.length || hall.disabled) {
      hall.replaceChildren(...data.halls.map(h => new Option(h.name, h.hall_id)));
      hall.disabled = false;
      $('#plate-meal').replaceChildren(...['Breakfast', 'Brunch', 'Lunch', 'Dinner'].filter(m => data.meals.includes(m)).map(m => new Option(m, m)));
      $('#plate-meal').value = 'Dinner';
      $('#plate-date').min = data.first_date || '';
      $('#plate-date').max = data.last_date || '';
      $('#plate-date').value = data.default_date || '';
    }
    if (params.get('hall')) hall.value = params.get('hall');
    if (params.get('meal')) $('#plate-meal').value = params.get('meal');
    if (params.get('date')) $('#plate-date').value = params.get('date');
    $('#plate-analyze').hidden = !data.photo_assist;
    if (params.get('date') || params.get('hall')) {
      $('#plate-builder').open = true;
      await loadBuilderMenu();
    }
  }

  async function loadBuilderMenu() {
    const version = ++builderVersion;
    selected.clear();
    updateTotals();
    $('#plate-dishes').innerHTML = '<p role="status">Loading menu…</p>';
    try {
      const params = new URLSearchParams({date: $('#plate-date').value, hall: $('#plate-hall').value, meal: $('#plate-meal').value});
      const data = await api(`menus/?${params}`);
      if (version !== builderVersion) return;
      builderMenu = data.menus[0] || null;
      if (!builderMenu) {
        $('#plate-dishes').innerHTML = empty('No menu for that hall, date, and meal. Try another one.');
        return;
      }
      $('#plate-dishes').innerHTML = builderMenu.stations.map(station => `<details ${STAPLE.test(station.name) ? '' : 'open'}><summary>${escape(station.name)} <span class="muted">${station.dishes.length}</span></summary>${station.dishes.map(dish => `
        <div class="plate-choice"><label><input type="checkbox" data-plate-dish="${dish.id}"> ${escape(dish.name)} <span class="muted">${dish.calories == null ? 'no nutrition data' : `${escape(dish.calories)} cal`}${dish.serving_size_amount == null ? '' : ` per ${escape(dish.serving_size_amount)} ${escape(dish.serving_size_unit)}`}</span></label>
        <select data-plate-servings="${dish.id}" aria-label="Servings of ${escape(dish.name)}" disabled>${SERVINGS.map(n => `<option value="${n}" ${n === 1 ? 'selected' : ''}>${n} serving${n === 1 ? '' : 's'}</option>`).join('')}</select></div>`).join('')}</details>`).join('');
      builderMenu.dishes = Object.fromEntries(builderMenu.stations.flatMap(s => s.dishes).map(d => [d.id, d]));
    } catch (error) {
      if (version === builderVersion) $('#plate-dishes').innerHTML = empty(error.message);
    }
  }

  function updateTotals() {
    const totals = Object.fromEntries(MACROS.map(([key]) => [key, 0]));
    let missing = 0;
    for (const {dish, servings} of selected.values()) {
      if (dish.calories == null) missing++;
      for (const [key] of MACROS) totals[key] += (dish[key] || 0) * servings;
    }
    $('#plate-totals').innerHTML = selected.size
      ? `<strong>Your plate:</strong> ${MACROS.map(([key, label, unit]) => `${Math.round(totals[key])}${unit} ${label}`).join(' · ')}${missing ? ` <span class="muted">(${missing} dish${missing === 1 ? ' has' : 'es have'} no nutrition data)</span>` : ''}`
      : '<span class="muted">Choose dishes to see your plate’s nutrition.</span>';
  }

  function setChoice(dishId, checked, servings) {
    const box = document.querySelector(`[data-plate-dish="${dishId}"]`);
    const select = document.querySelector(`[data-plate-servings="${dishId}"]`);
    if (!box || !builderMenu) return;
    box.checked = checked;
    select.disabled = !checked;
    if (servings) select.value = String(Number(servings));
    if (checked) selected.set(Number(dishId), {dish: builderMenu.dishes[dishId], servings: Number(select.value)});
    else selected.delete(Number(dishId));
    updateTotals();
  }

  for (const id of ['#plate-hall', '#plate-date', '#plate-meal']) $(id).addEventListener('change', loadBuilderMenu);
  $('#plate-dishes').addEventListener('change', event => {
    const box = event.target.closest('[data-plate-dish]');
    if (box) setChoice(box.dataset.plateDish, box.checked);
    const select = event.target.closest('[data-plate-servings]');
    if (select) setChoice(select.dataset.plateServings, true);
  });

  $('#plate-analyze').addEventListener('click', async () => {
    const photo = $('#plate-photo').files[0];
    if (!getUser()) { requireLogin('/plates'); return; }
    if (!photo || !builderMenu) { $('#plate-status').textContent = 'Choose the meal and a photo first.'; return; }
    const button = $('#plate-analyze');
    button.disabled = true;
    $('#plate-status').textContent = 'Looking at your photo…';
    try {
      const form = new FormData();
      form.append('menu', builderMenu.id);
      form.append('photo', photo);
      const result = await apiForm('plates/analyze-photo/', 'POST', form);
      for (const item of result.items) setChoice(item.dish, true, item.servings);
      $('#plate-status').textContent = result.items.length
        ? `Selected ${result.items.length} dish${result.items.length === 1 ? '' : 'es'} from your photo. Check them before posting. ${result.note}`
        : `No menu dishes recognized. ${result.note}`;
    } catch (error) {
      $('#plate-status').textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });

  $('#plate-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (!getUser()) { requireLogin('/plates'); return; }
    if (!builderMenu || !selected.size) { $('#plate-status').textContent = 'Choose at least one dish.'; return; }
    const button = event.target.querySelector('button[type="submit"]');
    button.disabled = true;
    try {
      const form = new FormData();
      form.append('menu', builderMenu.id);
      form.append('items', JSON.stringify([...selected].map(([dish, value]) => ({dish, servings: value.servings}))));
      form.append('caption', $('#plate-caption').value);
      form.append('rating', $('#plate-rating').value);
      form.append('is_public', $('#plate-public').checked);
      if ($('#plate-photo').files[0]) form.append('photo', $('#plate-photo').files[0]);
      await apiForm('plates/', 'POST', form);
      // Keep the chosen hall/date/meal; clear only what describes this plate.
      for (const id of ['#plate-caption', '#plate-rating', '#plate-photo']) $(id).value = '';
      $('#plate-public').checked = true;
      for (const id of [...selected.keys()]) setChoice(id, false);
      $('#plate-status').textContent = 'Plate posted.';
      tab = 'mine';
      await loadFeed();
    } catch (error) {
      $('#plate-status').textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });

  // ---------- Plate cards ----------
  function plateCard(plate) {
    const n = plate.nutrition;
    return `<article class="plate-card" data-plate="${plate.id}">
      ${plate.thumbnail_url ? `<a href="${escape(href(plate.photo_url))}" target="_blank" rel="noopener"><img src="${escape(href(plate.thumbnail_url))}" alt="Photo of ${escape(plate.author)}’s plate" loading="lazy"></a>` : ''}
      <div>
        <div class="section-heading"><strong>${escape(plate.author)}</strong><span class="muted">${escape(plate.menu.hall.replace(' Dining Hall', ''))} · ${escape(plate.menu.meal)} · ${formatDate(plate.menu.date)}</span></div>
        ${plate.rating ? `<p>Meal rating: ${escape(plate.rating)} / 5</p>` : ''}
        ${plate.caption ? `<p class="user-text">${escape(plate.caption)}</p>` : ''}
        <ul class="plate-items">${plate.items.map(item => `<li>${Number(item.servings) === 1 ? '' : `${Number(item.servings)} × `}<button type="button" class="text-button" data-open-dish="${item.dish}">${escape(item.name)}</button></li>`).join('')}</ul>
        <p class="muted">${Math.round(n.calories)} cal · ${Math.round(n.g_protein)}g protein · ${Math.round(n.g_carbs)}g carbs · ${Math.round(n.g_fat)}g fat${plate.missing_nutrition ? ` · ${plate.missing_nutrition} without nutrition data` : ''}${plate.is_public ? '' : ' · private'}</p>
        <div class="vote-controls"><button type="button" data-save-plate="${plate.id}" aria-pressed="${plate.my_saved}">${plate.my_saved ? 'Saved' : 'Save'}</button><span>${plate.save_count} save${plate.save_count === 1 ? '' : 's'}</span>
          <button type="button" data-plate-availability="${plate.id}">When can I eat this again?</button>
          ${plate.is_owner ? `<button type="button" data-delete-plate="${plate.id}">Delete</button>` : ''}</div>
        <div class="availability" data-availability-for="${plate.id}" aria-live="polite"></div>
      </div></article>`;
  }

  function availabilityMarkup(info) {
    const parts = [];
    if (info.upcoming.length) {
      parts.push(`<p><strong>On published menus:</strong></p><ul>${info.upcoming.map(m => `<li>${formatDate(m.date)} · ${escape(m.meal)}</li>`).join('')}</ul>`);
    } else {
      parts.push(`<p><strong>Not on published menus</strong> (published through ${formatDate(info.published_through)}).</p>`);
      parts.push(`<p>${escape(forecastText(info.forecast))}</p>`);
    }
    if (info.near.length) parts.push(`<p class="muted">Almost: ${info.near.map(m => `${formatDate(m.date)} ${escape(m.meal)} (missing ${m.missing.map(escape).join(', ')})`).join('; ')}</p>`);
    parts.push(`<p class="muted">The whole plate has been available on ${info.times_available} past day${info.times_available === 1 ? '' : 's'} at ${escape(info.hall)}.</p>`);
    return parts.join('');
  }

  async function showAvailability(id) {
    const box = document.querySelector(`[data-availability-for="${id}"]`);
    if (!box) return;
    if (box.innerHTML) { box.innerHTML = ''; return; }
    box.innerHTML = '<p role="status">Checking menus…</p>';
    try { box.innerHTML = availabilityMarkup(await api(`plates/${id}/availability/`)); }
    catch (error) { box.innerHTML = empty(error.message); }
  }

  // ---------- Feed ----------
  async function loadFeed() {
    const version = ++feedVersion;
    document.querySelectorAll('[data-plate-tab]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.plateTab === tab)));
    const params = new URLSearchParams(location.search);
    const query = new URLSearchParams({offset: feedOffset});
    if (tab === 'popular') query.set('sort', 'popular');
    if (tab === 'mine') query.set('mine', 1);
    if (tab === 'saved') query.set('saved', 1);
    if (params.get('dish')) query.set('dish', params.get('dish'));
    $('#plate-filter').hidden = !params.get('dish');
    if ((tab === 'mine' || tab === 'saved') && !getUser()) {
      $('#plate-feed').innerHTML = `<p>Sign in to see ${tab === 'mine' ? 'your' : 'saved'} plates. <a href="${href('/sign-in?next=%2Fplates')}">Sign in</a></p>`;
      return;
    }
    $('#plate-feed').innerHTML = '<p role="status">Loading plates…</p>';
    try {
      const data = await api(`plates/?${query}`);
      if (version !== feedVersion) return;
      $('#plate-feed').innerHTML = data.results.map(plateCard).join('') || empty(tab === 'mine' ? 'You have not posted a plate yet.' : 'No plates yet. Post the first one!');
      $('#plates-prev').disabled = feedOffset === 0;
      $('#plates-next').disabled = feedOffset + 30 >= data.count;
    } catch (error) {
      if (version === feedVersion) $('#plate-feed').innerHTML = empty(error.message);
    }
  }
  $('#plates-prev').addEventListener('click', () => { feedOffset = Math.max(0, feedOffset - 30); loadFeed(); });
  $('#plates-next').addEventListener('click', () => { feedOffset += 30; loadFeed(); });

  // ---------- Home watch list & activity ----------
  async function loadWatchlist() {
    const box = $('#watchlist');
    const version = ++sideVersion;
    $('#watchlist-section').hidden = !getUser();
    if (!getUser()) return;
    box.innerHTML = '<p role="status">Checking your plates…</p>';
    try {
      const data = await api('plates/watchlist/');
      if (version !== sideVersion) return;
      box.innerHTML = data.results.map(plate => `<li><strong>${plate.items.map(i => escape(i.name)).slice(0, 4).join(' + ')}${plate.items.length > 4 ? ' …' : ''}</strong> <span class="muted">(${escape(plate.menu.hall.replace(' Dining Hall', ''))})</span><br>${plate.next
        ? `Next on ${formatDate(plate.next.date)} · ${escape(plate.next.meal)}`
        : escape(forecastText(plate.forecast))}</li>`).join('') || '<li>Save a plate on the <a href="' + href('/plates') + '">Plates</a> page to see when it comes back.</li>';
    } catch (error) {
      if (version === sideVersion) box.innerHTML = `<li>${escape(error.message)}</li>`;
    }
  }

  async function loadActivity() {
    const version = ++sideVersion;
    if (!getUser()) {
      $('#activity-plates').innerHTML = `<p>Sign in to see your activity. <a href="${href('/sign-in?next=%2Factivity')}">Sign in</a></p>`;
      $('#activity-reviews').innerHTML = '';
      return;
    }
    $('#activity-plates').innerHTML = '<p role="status">Loading…</p>';
    try {
      const [plates, reviews] = await Promise.all([api('plates/?mine=1'), api('reviews/?mine=1')]);
      if (version !== sideVersion) return;
      $('#activity-plates').innerHTML = plates.results.map(plateCard).join('') || empty('No plates yet.');
      $('#activity-reviews').innerHTML = reviews.reviews.map(r => `<li><button type="button" class="text-button" data-open-dish="${r.dish}">${escape(r.dish_name)}</button> · ${escape(r.score)} / 5 <span class="muted">· ${new Date(r.created_at).toLocaleDateString()}</span>${r.comment ? `<br><span class="user-text">${escape(r.comment)}</span>` : ''}</li>`).join('') || '<li>No ratings yet.</li>';
    } catch (error) {
      if (version === sideVersion) $('#activity-plates').innerHTML = empty(error.message);
    }
  }

  // ---------- Shared buttons ----------
  document.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    try {
      if (button.dataset.plateTab) { tab = button.dataset.plateTab; feedOffset = 0; await loadFeed(); }
      if (button.dataset.plateAvailability) await showAvailability(button.dataset.plateAvailability);
      if (button.dataset.savePlate) {
        if (!getUser()) { requireLogin('/plates'); return; }
        button.disabled = true;
        const saved = button.getAttribute('aria-pressed') === 'true';
        const plate = await api(`plates/${button.dataset.savePlate}/save/`, saved ? 'DELETE' : 'PUT');
        button.setAttribute('aria-pressed', String(plate.my_saved));
        button.textContent = plate.my_saved ? 'Saved' : 'Save';
        button.nextElementSibling.textContent = `${plate.save_count} save${plate.save_count === 1 ? '' : 's'}`;
        button.disabled = false;
      }
      if (button.dataset.deletePlate && confirm('Delete this plate?')) {
        await api(`plates/${button.dataset.deletePlate}/`, 'DELETE');
        button.closest('.plate-card').remove();
      }
    } catch (error) {
      button.disabled = false;
      report(error.message);
    }
  });

  async function loadPage(path) {
    try {
      if (path === '/') await loadWatchlist();
      if (path === '/plates') { await setupBuilder(); await loadFeed(); }
      if (path === '/activity') await loadActivity();
    } catch (error) { report(error.message); }
  }

  function reset() {
    builderVersion++; feedVersion++; sideVersion++;
    tab = 'recent'; feedOffset = 0;
    selected.clear();
  }

  return {loadPage, reset};
}
