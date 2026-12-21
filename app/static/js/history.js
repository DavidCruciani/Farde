import { notify, send } from './app.js';

const format = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
for (const time of document.querySelectorAll('time[datetime]')) {
  time.textContent = format.format(new Date(time.dateTime));
}

const active = document.querySelector('.timeline [aria-current]');
const timeline = active.parentElement;
timeline.scrollTop = active.offsetTop - timeline.clientHeight / 3;
timeline.scrollLeft = active.offsetLeft - 8;

function source(id) {
  return JSON.parse(document.getElementById(id).textContent);
}

const diff = document.querySelector('vt-diff');
const preview = document.querySelector('#snapshot');
if (diff) {
  if (diff.clientWidth < 640) diff.setAttribute('view', 'unified');
  if (diff.clientWidth < 460) {
    for (const feature of ['search', 'copy', 'download', 'navigation']) diff.setAttribute(feature, 'false');
  }
  if (diff.clientWidth < 340) diff.setAttribute('badge', 'false');
  diff.addEventListener('vt-error', () => notify('Could not render the comparison.', true));
  diff.original = source('original');
  diff.modified = source('modified');
  import('../vendor/vitrine/esm/vt-diff.js');
}
if (preview) {
  preview.addEventListener('vt-error', () => notify('Could not render the preview.', true));
  // Only preview links get the version parameter. The saved source and diff stay exact.
  preview.content = source('source').replace(
    /(\]\(\s*<?|^\s{0,3}\[[^\]\n]+\]:\s*<?)(\/images\/[0-9a-f]{32})(?=[\s)>]|$)/gm,
    '$1$2?version=' + preview.dataset.version,
  );
  import('../vendor/vitrine/esm/vt-markdown.js');
}

const dialog = document.querySelector('#restore-dialog');
if (dialog) {
  const form = dialog.querySelector('form');
  document.querySelector('#restore').addEventListener('click', () => dialog.showModal());
  document.querySelector('#dismiss').addEventListener('click', () => dialog.close());
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    form.inert = true;
    try {
      const result = await send(form.dataset.target, 'POST', {
        version: Number(form.dataset.version),
        confirm_sharing: Boolean(form.elements.confirm_sharing?.checked),
      });
      location.assign(result.url);
    } catch (error) {
      form.inert = false;
      dialog.close();
      notify(error.message, true);
    }
  });
}
