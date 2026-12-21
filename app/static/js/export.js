import { send, notify } from './app.js';

const choices = [...document.querySelectorAll('#choices input')];
const filter = document.querySelector('#filter');
const all = document.querySelector('#select-all');
const clear = document.querySelector('#clear');
const download = document.querySelector('#download-zip');
const selected = () => choices.filter((item) => item.checked);
const shown = () => choices.filter((item) => !item.parentElement.hidden);

function update() {
  const visible = shown();
  const picked = selected().length;
  const checked = visible.filter((item) => item.checked).length;
  all.checked = visible.length > 0 && checked === visible.length;
  all.indeterminate = checked > 0 && checked < visible.length;
  all.disabled = visible.length === 0;
  all.nextElementSibling.textContent = 'Select all (' + visible.length + ')';
  document.querySelector('#no-matches').hidden = visible.length !== 0;
  const hidden = picked - checked;
  document.querySelector('.selection-count').textContent =
    picked + ' selected' + (hidden ? ' · ' + hidden + ' hidden by filter' : '');
  clear.hidden = picked === 0;
  download.disabled = picked === 0 || picked > 500;
  if (picked > 500) document.querySelector('.selection-count').textContent += ' · Limit 500';
}
filter.addEventListener('input', () => {
  const term = filter.value.trim().toLowerCase();
  for (const item of choices) {
    item.parentElement.hidden = !item.parentElement
      .querySelector('.doc-label')
      .textContent.toLowerCase()
      .includes(term);
  }
  update();
});
document.querySelector('#choices').addEventListener('change', update);
all.addEventListener('change', () => {
  for (const item of shown()) item.checked = all.checked;
  update();
});
clear.addEventListener('click', () => {
  for (const item of choices) item.checked = false;
  update();
});
download.addEventListener('click', async () => {
  const ids = selected().map((item) => item.value);
  const scope = document.querySelector('.export');
  const label = download.querySelector('span');
  scope.inert = download.disabled = true;
  label.textContent = 'Preparing…';
  try {
    const zip = await send('/export', 'POST', {
      ids,
      include_images: document.querySelector('#include-images').checked,
    });
    if (!(zip instanceof Blob)) throw new Error('Could not download the archive.');
    const anchor = document.createElement('a');
    anchor.href = URL.createObjectURL(zip);
    anchor.download = 'farde.zip';
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(anchor.href), 60000);
  } catch (error) {
    notify(error.message, true);
  } finally {
    scope.inert = false;
    label.textContent = 'Download ZIP';
    update();
  }
});
update();
