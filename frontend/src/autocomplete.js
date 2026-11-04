import { api } from './api/data.js';

export function dishAutocomplete(input, list, onSelect) {
  let timer, version = 0, names = [], active = -1;

  function close() {
    clearTimeout(timer);
    version++;
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    active = -1;
  }

  function highlight(index) {
    active = index;
    [...list.children].forEach((option, i) => option.setAttribute('aria-selected', String(i === active)));
    if (active >= 0) {
      input.setAttribute('aria-activedescendant', list.children[active].id);
      list.children[active].scrollIntoView({block:'nearest'});
    } else input.removeAttribute('aria-activedescendant');
  }

  function select(index) {
    if (!names[index]) return;
    input.value = names[index];
    close();
    onSelect(input.value);
  }

  input.addEventListener('input', () => {
    close();
    names = [];
    const query = input.value.trim();
    if (!query) return;
    const requestVersion = version;
    timer = setTimeout(async () => {
      try {
        const data = await api(`dishes/?${new URLSearchParams({q:query})}`);
        if (requestVersion !== version || input.value.trim() !== query || document.activeElement !== input) return;
        names = [...new Set(data.results.map(dish => dish.display_name || dish.name))]
          .sort((a,b) => Number(b.toLowerCase().startsWith(query.toLowerCase())) - Number(a.toLowerCase().startsWith(query.toLowerCase())) || a.localeCompare(b))
          .slice(0,8);
        list.replaceChildren(...names.map((name,index) => {
          const option = document.createElement('li');
          option.id = `dish-suggestion-${index}`;
          option.dataset.index = index;
          option.setAttribute('role','option');
          option.setAttribute('aria-selected','false');
          option.textContent = name;
          return option;
        }));
        list.hidden = !names.length;
        input.setAttribute('aria-expanded', String(Boolean(names.length)));
      } catch {
        if (requestVersion === version) close();
        // Search remains usable when suggestions cannot be loaded.
      }
    }, 180);
  });

  input.addEventListener('keydown', event => {
    if (event.key === 'Escape') { close(); return; }
    if (list.hidden) return;
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      highlight(event.key === 'ArrowDown' ? (active+1)%names.length : (active <= 0 ? names.length-1 : active-1));
    } else if (event.key === 'Enter' && active >= 0) {
      event.preventDefault();
      select(active);
    } else if (event.key === 'Enter' || event.key === 'Tab') close();
  });
  list.addEventListener('mousedown', event => event.preventDefault());
  list.addEventListener('click', event => {
    const option = event.target.closest('[role="option"]');
    if (option) select(Number(option.dataset.index));
  });
  input.addEventListener('blur', close);
  return {close};
}
