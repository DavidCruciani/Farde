let toastTimer;
export function notify(text, error = false) {
  const box = document.querySelector('#toast');
  box.textContent = text;
  box.classList.toggle('error', error);
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => {
      box.hidden = true;
    },
    error ? 8500 : 2800,
  );
}

export async function send(url, method, data) {
  const headers = { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content };
  let body = data;
  if (!(data instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(data);
  }
  const response = await fetch(url, { method, headers, body });
  if (response.ok && response.headers.get('Content-Type')?.startsWith('application/zip'))
    return response.blob();
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(result.error || 'Unable to save. Check your connection and try again.');
  return result;
}

const sidebar = document.querySelector('#sidebar');
const shade = document.querySelector('#shade');
const mobile = matchMedia('(max-width: 800px)');
function showSide(show) {
  document.body.classList.toggle('side-open', mobile.matches && show);
  document.body.classList.toggle('collapsed', !mobile.matches && !show);
  shade.hidden = !mobile.matches || !show;
  sidebar.inert = !show;
}
if (sidebar) {
  showSide(!mobile.matches);
  mobile.addEventListener('change', () => showSide(!mobile.matches));
  document.querySelectorAll('[data-sidebar]').forEach((button) => {
    button.addEventListener('click', () => showSide(sidebar.inert));
  });
  shade.addEventListener('click', () => showSide(false));
  const search = document.querySelector('#quick-search');
  if (!navigator.platform.includes('Mac')) document.querySelector('kbd').textContent = 'Ctrl K';
  document.addEventListener('keydown', (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      showSide(true);
      search.focus();
      search.select();
    }
    if (event.key === 'Escape' && mobile.matches) showSide(false);
  });
}
for (const toggle of document.querySelectorAll('.toggle')) {
  toggle.addEventListener('click', () => {
    const isOpen = toggle.getAttribute('aria-expanded') === 'true';
    toggle.setAttribute('aria-expanded', String(!isOpen));
    toggle.closest('.branch').querySelector('.children').hidden = isOpen;
  });
}
for (const field of document.querySelectorAll('[data-autosubmit]')) {
  field.addEventListener('change', () => field.form.requestSubmit());
}
function closeMenus(event) {
  for (const menu of document.querySelectorAll('details.popover[open]')) {
    if (event.key === 'Escape' || !menu.contains(event.target) || event.target.closest('.menu')) {
      menu.open = false;
    }
  }
}
document.addEventListener('click', closeMenus);
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') closeMenus(event);
});
for (const button of document.querySelectorAll('[data-copy]')) {
  button.addEventListener('click', async () => {
    const value =
      button.dataset.copy === 'url' ? location.href : document.querySelector(button.dataset.copy).value;
    try {
      await navigator.clipboard.writeText(value);
      notify('Link copied');
    } catch {
      window.prompt('Copy this link', value);
    }
  });
}

// Highlight only text that the server has already scoped to this reader.
const query = document.querySelector('.search-bar input')?.value.trim();
if (query) {
  for (const el of document.querySelectorAll('.result h2 a, .excerpt')) {
    const text = el.textContent;
    const start = text.toLowerCase().indexOf(query.toLowerCase());
    if (start < 0) continue;
    const mark = document.createElement('mark');
    mark.textContent = text.slice(start, start + query.length);
    el.replaceChildren(text.slice(0, start), mark, text.slice(start + query.length));
  }
}
