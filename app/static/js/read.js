import { notify, send } from './app.js';
import '../vendor/vitrine/esm/vt-markdown.js';

const path = location.pathname;
const reading = document.querySelector('.reading');
const version = Number(reading.dataset.version);
const star = document.querySelector('#star');
star.addEventListener('click', async () => {
  star.disabled = true;
  try {
    const starred = star.getAttribute('aria-pressed') !== 'true';
    await send(path + '/star', 'POST', { starred });
    star.setAttribute('aria-pressed', String(starred));
    const count = document.querySelector('[data-count="starred"]');
    count.textContent = Number(count.textContent) + (starred ? 1 : -1);
    notify(starred ? 'Added to Starred' : 'Removed from Starred');
  } catch (error) {
    notify(error.message, true);
  } finally {
    star.disabled = false;
  }
});

async function manage(url, method, data = {}) {
  try {
    const result = await send(url, method, { version, ...data });
    location.assign(result.url);
  } catch (error) {
    notify(error.message, true);
  }
}
document.querySelector('[data-lock]')?.addEventListener('click', (event) => {
  manage(path + '/access', 'POST', { locked: event.currentTarget.dataset.lock === 'true' });
});
const confirm = document.querySelector('#confirm');
document.querySelector('#delete')?.addEventListener('click', () => confirm.showModal());
confirm.addEventListener('close', () => {
  if (confirm.returnValue === 'delete') manage(path, 'DELETE');
});

// Vitrine renders inside a shadow root. Use its IDs, including duplicate suffixes,
// so Markdown links, table of contents links and bookmarked URLs agree.
const article = document.querySelector('#article');
const outline = document.querySelector('#outline');
const toggle = document.querySelector('#toggle-toc');
const nav = outline.querySelector('nav');
const motion = matchMedia('(prefers-reduced-motion: reduce)');
let entries = [];
let active;
let initial = true;
let scheduled = false;
function showOutline(open) {
  outline.classList.toggle('show', open);
  if (open) revealActive();
  toggle.setAttribute('aria-expanded', String(open));
}
toggle.addEventListener('click', () => showOutline(!outline.classList.contains('show')));
document.addEventListener('click', (event) => {
  if (!outline.contains(event.target) && !toggle.contains(event.target)) showOutline(false);
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') showOutline(false);
});
function goTo(id, smooth = true) {
  const heading = entries.find((entry) => entry.heading.id === id)?.heading;
  showOutline(false);
  if (!heading && id) return;
  const top = heading ? heading.getBoundingClientRect().top + scrollY - 92 : 0;
  // A short final section still needs room to land below the sticky bar.
  if (heading) {
    const last = entries.at(-1).heading.getBoundingClientRect();
    const bottom = reading.getBoundingClientRect().bottom;
    const gap = Math.ceil(last.top + innerHeight - 92 - bottom);
    if (gap > 0 && top + innerHeight >= bottom) {
      reading.style.paddingBottom = parseFloat(getComputedStyle(reading).paddingBottom) + gap + 'px';
    }
  }
  scrollTo({ top, behavior: smooth && !motion.matches ? 'smooth' : 'instant' });
  heading?.focus({ preventScroll: true });
}
function update() {
  scheduled = false;
  if (!entries.length) return;
  let first = 0;
  let end = entries.length;
  while (first + 1 < end) {
    const mid = Math.floor((first + end) / 2);
    if (entries[mid].heading.getBoundingClientRect().top <= 110) first = mid;
    else end = mid;
  }
  let next = entries[first];
  if (scrollY > 0 && innerHeight + scrollY >= document.documentElement.scrollHeight - 2) {
    next = entries.at(-1);
  }
  if (next === active) return;
  active?.link.removeAttribute('aria-current');
  active = next;
  active.link.setAttribute('aria-current', 'location');
  revealActive();
}
function revealActive() {
  if (!active) return;
  const box = nav.getBoundingClientRect();
  const link = active.link.getBoundingClientRect();
  if (link.top < box.top || link.bottom > box.bottom) {
    nav.scrollTop += link.top - box.top - box.height / 2;
  }
}
function schedule() {
  if (!scheduled) requestAnimationFrame(update);
  scheduled = true;
}
function followHash(smooth) {
  try {
    goTo(decodeURIComponent(location.hash.slice(1)), smooth);
  } catch {
    /* Invalid URL fragment */
  }
}
function buildOutline() {
  const headings = [...article.shadowRoot.querySelectorAll('[part="markdown"] :is(h1,h2,h3,h4,h5,h6)[id]')];
  outline.hidden = toggle.hidden = !headings.length;
  const min = headings.reduce((level, h) => Math.min(level, Number(h.tagName[1])), 6);
  nav.replaceChildren();
  entries = headings.map((heading) => {
    const link = document.createElement('a');
    link.textContent = heading.textContent.trim() || heading.querySelector('img')?.alt || heading.id;
    link.href = '#' + encodeURIComponent(heading.id);
    link.style.paddingLeft = 15 + 13 * (Number(heading.tagName[1]) - min) + 'px';
    heading.style.scrollMarginTop = '92px';
    link.addEventListener('click', (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (location.hash !== link.hash) history.pushState(null, '', link.hash);
      goTo(heading.id);
    });
    nav.append(link);
    return { link, heading };
  });
  if (initial && location.hash && headings.length) {
    // Recheck the bookmarked position once the document fonts are ready.
    followHash(false);
    const anchor = location.hash;
    const original = window.scrollY;
    document.fonts.ready.then(() => {
      if (location.hash === anchor && Math.abs(scrollY - original) < 3) followHash(false);
    });
  }
  if (headings.length) initial = false;
  schedule();
}
if (article) {
  article.addEventListener('vt-ready', buildOutline);
  article.addEventListener('vt-error', () =>
    notify('Cannot render this document. Download the Markdown to view the source.', true),
  );
  article.content = JSON.parse(document.querySelector('#source').textContent);
  new ResizeObserver(schedule).observe(article);
  addEventListener('scroll', schedule, { passive: true });
  addEventListener('resize', schedule);
  addEventListener('hashchange', () => followHash(false));
  document.querySelector('#top').addEventListener('click', () => {
    history.pushState(null, '', path);
    goTo('');
  });
}
