import {api} from './api/data.js';
import {dishAutocomplete} from './autocomplete.js';
import {href, route} from './base.js';
import {renderGrid} from '@giphy/js-components';
import {fetchGifPage, gifMediaUrl} from './giphy.js';
import {imageSource, mediaMarkup} from './media.js';
import {formatDate, forecastText} from './plates.js';
const $ = selector => document.querySelector(selector);
const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
const empty = text => `<p class="empty">${escape(text)}</p>`;
const rating = dish => dish.average_rating == null ? 'No ratings yet' : `${Number(dish.average_rating).toFixed(1)} / 5 · ${dish.rating_count} rating${dish.rating_count === 1 ? '' : 's'}`;
const calories = dish => [dish.serving_size_amount == null ? '' : `${escape(dish.serving_size_amount)} ${escape(dish.serving_size_unit)}`, dish.calories == null ? '' : `${escape(dish.calories)} cal`].filter(Boolean).join(' · ');
const dishRating = dish => dish.average_rating == null ? '' : `<span class="dish-rating" title="Average of ${dish.rating_count} rating${dish.rating_count === 1 ? '' : 's'}"><span aria-hidden="true">★</span> ${Number(dish.average_rating).toFixed(1)} <span class="muted">(${dish.rating_count})</span></span>`;
const dishRow = dish => { const cal = calories(dish); return `<button type="button" class="dish-row" data-open-dish="${dish.id}"><span><strong>${escape(dish.display_name || dish.name)}</strong><span class="dish-labels">${(dish.labels || []).map(label => `<span class="tag">${escape(label)}</span>`).join('')}${cal ? `<span class="dish-calories">${cal}</span>` : ''}</span></span><span class="dish-side">${dishRating(dish)} <span aria-hidden="true">›</span></span></button>`; };

export function createDining({getUser, requireLogin, report}) {
  let meta = null, metadataPromise = null, meal = 'Dinner', offset = 0, query = '';
  let metadataLoadedAt = 0;
  let menuVersion = 0, searchVersion = 0, detailVersion = 0, pageVersion = 0;
  let gifGridCleanup = null;
  const modal = $('#dish-dialog');
  $('#close-dish').addEventListener('click', () => { detailVersion++; modal.close(); });
  modal.addEventListener('click', event => {
    if (event.target !== modal) return;
    const box = modal.getBoundingClientRect();
    if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) {
      detailVersion++;
      modal.close();
    }
  });

  async function metadata() {
    if (meta && Date.now() - metadataLoadedAt < 5 * 60 * 1000) return meta;
    if (!metadataPromise) metadataPromise = api('dining/metadata/').then(data => {
      meta = data;
      metadataLoadedAt = Date.now();
      const selectedHall = $('#hall').value;
      $('#hall').replaceChildren(...data.halls.map(hall => new Option(hall.name, hall.hall_id)));
      if (data.halls.some(hall => hall.hall_id === selectedHall)) $('#hall').value = selectedHall;
      $('#hall').disabled = false;
      const supported = ['Breakfast','Lunch','Dinner','Brunch'].filter(name => data.meals.includes(name));
      const extra = data.meals.filter(name => !supported.includes(name));
      $('#meal-tabs').innerHTML = [...supported, ...extra].map(name => `<button type="button" data-menu-meal="${escape(name)}" aria-pressed="${name === meal}">${escape(name)}</button>`).join('');
      $('#menu-date').min = data.first_date || '';
      $('#menu-date').max = data.last_date || '';
      const selectedDate = $('#menu-date').value;
      if (!selectedDate || !data.first_date || selectedDate < data.first_date || selectedDate > data.last_date) {
        $('#menu-date').value = data.default_date || data.last_date || '';
      }
      const refreshed = data.last_successful_refresh?.finished_at;
      $('#menu-availability').textContent = (data.first_date
        ? `Available menus: ${data.first_date} through ${data.last_date}. Future menus may change.`
        : 'Menus have not been published yet.')
        + (refreshed ? ` Menus last refreshed ${new Date(refreshed).toLocaleString()}.` : ' No automatic menu refresh has run yet.')
        + (data.last_refresh?.status === 'failed' ? ' The most recent refresh failed.' : '');
      return data;
    }).finally(() => { metadataPromise = null; });
    return metadataPromise;
  }

  async function loadMenu() {
    const version = ++menuVersion;
    $('#menu-content').innerHTML = '<p role="status">Loading menu…</p>';
    try {
      await metadata();
      if (!$('#menu-date').value) { $('#menu-content').innerHTML = empty('No menus available.'); return; }
      const selectedDate = $('#menu-date').value;
      $('#previous-date').disabled = Boolean(meta.first_date && selectedDate <= meta.first_date);
      $('#next-date').disabled = Boolean(meta.last_date && selectedDate >= meta.last_date);
      $('#menu-date-label').textContent = new Intl.DateTimeFormat('en-US',{weekday:'long',month:'short',day:'numeric',year:'numeric',timeZone:'UTC'}).format(new Date(`${selectedDate}T12:00:00Z`));
      document.querySelectorAll('[data-menu-meal]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.menuMeal === meal)));
      const params = new URLSearchParams({date:selectedDate,hall:$('#hall').value,meal});
      const data = await api(`menus/?${params}`);
      if (version !== menuVersion) return;
      const plateLink = `/plates?${new URLSearchParams({date: selectedDate, hall: $('#hall').value, meal})}`;
      $('#menu-content').innerHTML = data.menus.length ? data.menus.map(menu => `<div class="section-heading"><h2>${escape(menu.hall)} · ${escape(menu.meal)}</h2><a href="${escape(plateLink)}">Post a plate from this meal</a></div><div class="stations">${menu.stations.map((station,index) => `<details ${index === 0 ? 'open' : ''}><summary>${escape(station.name)} <span class="muted">${station.dishes.length}</span></summary>${station.dishes.map(dishRow).join('')}</details>`).join('')}</div>`).join('') : empty('No menu available for this selection. Try another date or meal.');
      if (getUser() && data.menus.length) markRecommended(params, version);
    } catch (error) { if (version === menuVersion) $('#menu-content').innerHTML = empty(error.message); }
  }
  async function markRecommended(params, version) {
    try {
      const data = await api(`recommendations/?${params}&limit=8`);
      if (version !== menuVersion) return;
      for (const dish of data.results) {
        for (const row of document.querySelectorAll(`#menu-content [data-open-dish="${dish.id}"] strong`)) {
          row.insertAdjacentHTML('afterend', ` <span class="tag recommended" title="${escape(dish.reason)}">Recommended for you</span>`);
        }
      }
    } catch { /* Badges are optional; the menu itself already loaded. */ }
  }
  $('#hall').addEventListener('change', loadMenu);
  $('#menu-date').addEventListener('change', () => { if ($('#menu-date').validity.valid && $('#menu-date').value) loadMenu(); });
  for (const [id, change] of [['previous-date',-1],['next-date',1]]) $("#"+id).addEventListener('click', () => {
    if (!$('#menu-date').value) return;
    const date = new Date(`${$('#menu-date').value}T12:00:00Z`);
    date.setUTCDate(date.getUTCDate()+change);
    const next = date.toISOString().slice(0,10);
    if ((meta?.first_date && next < meta.first_date) || (meta?.last_date && next > meta.last_date)) return;
    $('#menu-date').value = next; loadMenu();
  });

  async function searchDishes() {
    const version = ++searchVersion;
    $('#dish-results').innerHTML = '<p role="status">Loading dishes…</p>';
    try {
      const data = await api(`dishes/?${new URLSearchParams({q:query,offset})}`);
      if (version !== searchVersion) return;
      $('#dish-count').textContent = `${data.count} dishes${data.count ? ` · showing ${offset+1}–${Math.min(offset+30,data.count)}` : ''}`;
      $('#dish-results').innerHTML = data.results.map(dishRow).join('') || empty('No dishes match your search.');
      $('#dishes-prev').disabled = offset === 0;
      $('#dishes-next').disabled = offset+30 >= data.count;
    } catch (error) { if (version === searchVersion) $('#dish-results').innerHTML = empty(error.message); }
  }
  const autocomplete = dishAutocomplete($('#dish-search'), $('#dish-suggestions'), value => {
    query=value;offset=0;searchDishes();
  });
  $('#dish-search-form').addEventListener('submit', event => {event.preventDefault();autocomplete.close();query=$('#dish-search').value;offset=0;searchDishes();});
  $('#dishes-prev').addEventListener('click',()=>{offset=Math.max(0,offset-30);searchDishes();});
  $('#dishes-next').addEventListener('click',()=>{offset+=30;searchDishes();});

  function reviewMarkup(review) {
    return `<article class="review"><div class="section-heading"><strong>${escape(review.author)}</strong><span>${review.score} / 5</span></div><p><button type="button" class="text-button" data-open-dish="${review.dish}">${escape(review.dish_name)}</button></p><p class="user-text">${escape(review.comment)}</p>${mediaMarkup(review.media_url, `Attachment from ${review.author}`)}${review.is_owner ? `<p><button type="button" data-open-dish="${review.dish}">Edit review</button> <button type="button" data-delete-review="${review.id}">Delete review</button></p>` : ''}</article>`;
  }
  function updateMediaPreview(form) {
    const box = form?.querySelector('[data-media-preview]');
    if (!box) return;
    const value = form.querySelector('[name="media_url"]').value.trim();
    box.innerHTML = imageSource(value) ? mediaMarkup(value, 'Your selected GIF') : '';
  }
  function clearGifGrid() {
    if (gifGridCleanup) gifGridCleanup();
    gifGridCleanup = null;
  }
  function renderGifGrid(box, query) {
    const status = box.querySelector('[data-gif-status]');
    const target = box.querySelector('[data-gif-results]');
    clearGifGrid();
    target.innerHTML = '';
    status.textContent = '';
    const empty = offset => ({data: [], pagination: {total_count: 0, count: 0, offset}, meta: {status: 200, msg: 'OK', response_id: ''}});
    try {
      gifGridCleanup = renderGrid({
        width: target.clientWidth || box.clientWidth || 480,
        columns: 3,
        gutter: 6,
        noLink: true,
        fetchGifs: async offset => {
          if (offset > 4999) return empty(offset);
          try {
            const result = await fetchGifPage(query, offset);
            status.textContent = '';
            return result;
          } catch (error) {
            status.textContent = error.status === 503 ? 'GIF search is not configured.'
              : error.status === 429 ? 'GIF search has hit its hourly limit. Try again later.'
              : 'GIF search is unavailable right now.';
            return empty(offset);
          }
        },
        onGifClick: (gif, event) => {
          event?.preventDefault?.();
          const url = gifMediaUrl(gif);
          if (!url) return;
          const form = box.closest('.review-form');
          form.querySelector('[name="media_url"]').value = url;
          updateMediaPreview(form);
          box.hidden = true;
          form.querySelector('[data-gif-search]').textContent = 'Change GIF';
        },
      }, target);
    } catch {
      status.textContent = 'GIF search is unavailable right now.';
    }
  }
  function scheduleMarkup(dish) {
    const halls = (dish.schedule || []).map(hall => `<li><strong>${escape(hall.hall)}</strong>: ${hall.upcoming.length
      ? `next on ${hall.upcoming.map(m => `${formatDate(m.date)} ${escape(m.meal)}`).join(', ')}`
      : escape(forecastText(hall.forecast))}${hall.last_served ? ` <span class="muted">Last served ${formatDate(hall.last_served)}; served on ${hall.times_served} past days.</span>` : ''}</li>`).join('');
    const often = (dish.often_with || []).map(other => `<li><button type="button" class="text-button" data-open-dish="${other.id}">${escape(other.name)}</button> <span class="muted">(${other.plates} plate${other.plates === 1 ? '' : 's'})</span></li>`).join('');
    return `<h3>When it’s served</h3>${halls ? `<ul>${halls}</ul>` : '<p>Not on any menu we have.</p>'}`
      + (often ? `<h3>Often eaten with</h3><ul>${often}</ul>` : '')
      + `<p><a href="${href(`/plates?dish=${dish.id}`)}">See plates with this dish</a></p>`;
  }
  async function openDish(id, target = '#dish-dialog-content') {
    const version = ++detailVersion;
    const container = $(target);
    clearGifGrid();
    container.innerHTML = '<p role="status">Loading dish…</p>';
    if (target === '#dish-dialog-content' && !modal.open) modal.showModal();
    try {
      const [dish, data] = await Promise.all([api(`dishes/${id}/`), api(`reviews/?dish=${id}`)]);
      if (version !== detailVersion) return;
      const own = dish.my_review;
      const nutrition = Object.entries(dish.nutrition).filter(([,value]) => value != null).map(([key,value]) => {
        const [unit,...name] = key.split('_');
        return `<div class="nutrition-row"><span>${escape(name.join(' '))}</span><strong>${escape(value)} ${escape(unit)}</strong></div>`;
      }).join('');
      container.innerHTML = `<h2>${escape(dish.display_name || dish.name)}</h2><p>${escape(dish.description)}</p><p>${(dish.labels || []).map(label => `<span class="tag">${escape(label)}</span>`).join(' ')}</p><div class="dish-columns"><div class="dish-details"><details open><summary>Nutrition information</summary><div class="nutrition"><h3>Nutrition Facts</h3><p>Serving size: ${dish.serving_size_amount == null ? 'Not provided' : `${escape(dish.serving_size_amount)} ${escape(dish.serving_size_unit)}`}</p><div class="nutrition-row calories"><span>Calories</span><strong>${dish.calories == null ? 'Not provided' : escape(dish.calories)}</strong></div>${nutrition || '<p>No additional nutrient values provided.</p>'}</div></details><h3>Ingredients</h3><p>${escape(dish.ingredients || 'Not provided')}</p>${scheduleMarkup(dish)}</div><div class="dish-reviews"><h3>Student reviews</h3><p>${escape(rating(dish))}</p><div class="trend" data-trend-dish="${id}"><p>How does it compare to usual today?</p><p><button type="button" data-trend-vote="1" aria-pressed="${dish.trend?.my_vote === 1}">👍 Better</button> <button type="button" data-trend-vote="0" aria-pressed="${dish.trend?.my_vote === 0}">😐 About average</button> <button type="button" data-trend-vote="-1" aria-pressed="${dish.trend?.my_vote === -1}">👎 Worse</button></p><p class="muted" data-trend-counts>${dish.trend?.better || 0} better · ${dish.trend?.average || 0} average · ${dish.trend?.worse || 0} worse</p></div>${getUser() ? `<form class="review-form" data-dish="${id}"><label>Rating<select name="score">${[0.5,1,1.5,2,2.5,3,3.5,4,4.5,5].map(n=>`<option value="${n}" ${Number(own?.score) === n ? 'selected' : ''}>${n} / 5</option>`).join('')}</select></label><label>Comment<textarea name="comment" maxlength="4000" rows="3">${escape(own?.comment || '')}</textarea></label><label>Image or Giphy link (optional, shown with your review)<input name="media_url" type="url" value="${escape(own?.media_url || '')}" /></label><p class="media-picker-row"><button type="button" data-gif-search="1">Search GIFs</button></p><div class="media-preview" data-media-preview>${own?.media_url && imageSource(own.media_url) ? mediaMarkup(own.media_url, 'Your selected GIF') : ''}</div><div class="gif-picker" data-gif-picker hidden><div class="gif-search-row"><input type="search" data-gif-query placeholder="Search Giphy…" aria-label="Search Giphy" /><button type="button" data-gif-submit="1">Search</button><button type="button" data-gif-close="1">Close</button></div><p class="muted" data-gif-status role="status"></p><div class="gif-results" data-gif-results></div></div><button type="submit">${own ? 'Update' : 'Save'} review</button><p class="review-status" role="status"></p></form>` : `<button type="button" data-login-dish="${id}">Sign in to rate or comment</button>`}<h3>Ratings &amp; comments</h3>${data.reviews.map(reviewMarkup).join('') || '<p>No reviews yet. Be the first to leave one.</p>'}</div></div>`;
    } catch(error) { if(version === detailVersion) container.innerHTML=empty(error.message); }
  }

  async function loadReviews() {
    const version = ++pageVersion;
    $('#reviews-list').innerHTML='<p>Loading reviews…</p>';
    try { const data=await api('reviews/'); if(version===pageVersion) $('#reviews-list').innerHTML=data.reviews.map(reviewMarkup).join('')||empty('No reviews yet. Choose a dish to leave the first one.'); }
    catch(error){if(version===pageVersion) $('#reviews-list').innerHTML=empty(error.message);}
  }
  async function loadSuggestions() {
    const version = ++pageVersion;
    $('#suggestions-list').innerHTML='<p>Loading suggestions…</p>';
    try {
      const data=await api('suggestions/'); if(version!==pageVersion)return;
      $('#suggestions-list').innerHTML=data.suggestions.map(s=>`<article class="review"><strong>${escape(s.author)}</strong><p class="user-text">${escape(s.content)}</p><div class="vote-controls"><button type="button" data-vote="1" data-suggestion="${s.id}" aria-pressed="${s.my_vote===1}">Upvote</button><span>${s.score} votes</span><button type="button" data-vote="-1" data-suggestion="${s.id}" aria-pressed="${s.my_vote===-1}">Downvote</button>${s.is_owner?`<button type="button" data-edit-suggestion="${s.id}">Edit</button><button type="button" data-delete-suggestion="${s.id}">Delete</button>`:''}</div></article>`).join('')||empty('No suggestions yet. Add a dish you would like to see.');
    }catch(error){if(version===pageVersion)$('#suggestions-list').innerHTML=empty(error.message);}
  }
  let editingSuggestion=null;
  $('#suggestion-form').addEventListener('submit', async event=>{
    event.preventDefault();if(!getUser()){requireLogin('/suggestions');return;}
    const button=event.target.querySelector('button');button.disabled=true;
    try{
      await api(editingSuggestion?`suggestions/${editingSuggestion}/`:'suggestions/',editingSuggestion?'PUT':'POST',{content:$('#suggestion').value});
      editingSuggestion=null;event.target.reset();button.textContent='Submit suggestion';$('#suggestion-status').textContent='Suggestion saved.';await loadSuggestions();
    }catch(error){$('#suggestion-status').textContent=error.message;}finally{button.disabled=false;}
  });

  function whyMarkup(signals) {
    if (!signals || signals.own_rating != null) return '';
    const share = Math.round(signals.collaborative_weight * 100);
    const rows = [['Dish average + your survey', signals.survey], ['Dishes you rated that correlate with this one', signals.similar_dishes], ['Students with similar taste', signals.similar_students]];
    return `<details class="why"><summary>Why this?</summary><ul>${rows.map(([label, value]) => `<li>${label}: ${value == null ? 'not enough data' : `${value} / 5`}</li>`).join('')}</ul><p class="muted">Your ratings decide ${share}% of the score; the survey-based estimate decides the rest. The more you rate, the more your ratings count.</p></details>`;
  }
  async function loadRecommendations(){
    const version=++pageVersion;
    if(!getUser()){$('#recommendations-list').innerHTML=`<p>Sign in to see recommendations based on your saved preferences and ratings.</p><a href="${href('/sign-in?next=%2Frecommendations')}">Sign in</a>`;return;}
    $('#recommendations-list').innerHTML='<p>Finding dishes…</p>';
    try{const data=await api('recommendations/');if(version!==pageVersion)return;$('#recommendations-list').innerHTML=`<p class="muted">For ${formatDate(data.date)} · based on ${data.rated_count} of your ratings plus your survey.</p>`+(data.results.map(d=>`<div class="recommended-dish">${dishRow(d)}<p class="muted">Predicted ${escape(d.predicted_rating)} / 5${d.reason ? ` · ${escape(d.reason)}` : ''} · ${escape(d.meals.join(', '))}</p>${whyMarkup(d.signals)}</div>`).join('')||empty('No new dishes match your preferences.'))+(data.favorites?.length?`<h2>Your favorites on this menu</h2>${data.favorites.map(d=>`<div class="recommended-dish">${dishRow(d)}<p class="muted">${escape(d.reason)} · ${escape(d.meals.join(', '))}</p></div>`).join('')}`:'');}
    catch(error){if(version===pageVersion)$('#recommendations-list').innerHTML=empty(error.message);}
  }

  document.addEventListener('submit',async event=>{
    if(!event.target.matches('.review-form'))return;
    event.preventDefault();if(!getUser()){requireLogin('/reviews');return;}
    const form=event.target, button=form.querySelector('button[type="submit"]'), values=new FormData(form);
    button.disabled=true;
    try{await api('reviews/','POST',{dish:Number(form.dataset.dish),score:Number(values.get('score')),comment:values.get('comment'),media_url:values.get('media_url')});await openDish(form.dataset.dish,form.closest('#dish-page-content')?'#dish-page-content':'#dish-dialog-content');}
    catch(error){form.querySelector('.review-status').textContent=error.message;button.disabled=false;}
  });
  document.addEventListener('click',async event=>{
    const button=event.target.closest('button');if(!button)return;
    try{
      if(button.dataset.gifSearch){const form=button.closest('.review-form'),box=form.querySelector('[data-gif-picker]'),opening=box.hidden;box.hidden=!opening;button.textContent=opening?'Hide GIF search':'Search GIFs';if(opening){box.querySelector('[data-gif-query]').focus();if(!box.dataset.loaded){box.dataset.loaded='1';renderGifGrid(box,box.querySelector('[data-gif-query]').value.trim());}}return;}
      if(button.dataset.gifSubmit){const box=button.closest('[data-gif-picker]');renderGifGrid(box,box.querySelector('[data-gif-query]').value.trim());return;}
      if(button.dataset.gifClose){const box=button.closest('[data-gif-picker]');box.hidden=true;box.closest('.review-form').querySelector('[data-gif-search]').textContent='Search GIFs';return;}
      if(button.dataset.menuMeal){meal=button.dataset.menuMeal;await loadMenu();}
      if(button.dataset.openDish)await openDish(button.dataset.openDish);
      if(button.dataset.loginDish){modal.close();requireLogin(`/dish?id=${button.dataset.loginDish}`);}
      if(button.dataset.deleteReview){button.disabled=true;await api(`reviews/${button.dataset.deleteReview}/`,'DELETE');modal.close();await loadPage(route());}
      if(button.dataset.trendVote){const wrap=button.closest('[data-trend-dish]'),dishId=wrap.dataset.trendDish;if(!getUser()){requireLogin(`/dish?id=${dishId}`);return;}button.disabled=true;try{const pressed=button.getAttribute('aria-pressed')==='true';const trend=await api(`dishes/${dishId}/trend-vote/`,pressed?'DELETE':'POST',pressed?undefined:{value:Number(button.dataset.trendVote)});wrap.querySelectorAll('[data-trend-vote]').forEach(b=>b.setAttribute('aria-pressed',String(Number(b.dataset.trendVote)===trend.my_vote)));wrap.querySelector('[data-trend-counts]').textContent=`${trend.better} better · ${trend.average} average · ${trend.worse} worse`;}finally{button.disabled=false;}return;}
      if(button.dataset.vote){if(!getUser()){requireLogin('/suggestions');return;}button.disabled=true;await api(`suggestions/${button.dataset.suggestion}/vote/`,'PUT',{value:button.getAttribute('aria-pressed')==='true'?0:Number(button.dataset.vote)});await loadSuggestions();}
      if(button.dataset.deleteSuggestion){await api(`suggestions/${button.dataset.deleteSuggestion}/`,'DELETE');await loadSuggestions();}
      if(button.dataset.editSuggestion){const data=await api('suggestions/');const suggestion=data.suggestions.find(s=>s.id===Number(button.dataset.editSuggestion));if(suggestion){editingSuggestion=suggestion.id;$('#suggestion').value=suggestion.content;$('#suggestion-form button').textContent='Update suggestion';$('#suggestion').focus();}}
    }catch(error){button.disabled=false;report(error.message);}
  });
  document.addEventListener('input',event=>{
    if(event.target.matches('.review-form [name="media_url"]'))updateMediaPreview(event.target.closest('.review-form'));
  });
  document.addEventListener('keydown',event=>{
    if(event.key!=='Enter'||!event.target.matches('[data-gif-query]'))return;
    event.preventDefault();
    renderGifGrid(event.target.closest('[data-gif-picker]'),event.target.value.trim());
  });
  async function loadPage(path){
    if(path==='/')metadata().catch(error=>report(error.message));
    if(path==='/menus')await loadMenu();
    if(path==='/dishes')await searchDishes();
    if(path==='/dish'){
      const id=new URLSearchParams(location.search).get('id');
      if(id&&/^\d+$/.test(id))await openDish(id,'#dish-page-content');
      else $('#dish-page-content').innerHTML=empty('Choose a dish from a menu or search.');
    }
    if(path==='/reviews')await loadReviews();
    if(path==='/suggestions')await loadSuggestions();
    if(path==='/recommendations')await loadRecommendations();
  }
  function reset(){detailVersion++;pageVersion++;modal.close();editingSuggestion=null;clearGifGrid();$('#suggestion-form').reset();$('#suggestion-form button').textContent='Submit suggestion';}
  return {loadPage,reset};
}
