import { notify, send } from './app.js';
import { photosFromPhone } from './photo.js';
import '../vendor/vitrine/esm/vt-markdown.js';
import '../vendor/vitrine/esm/vt-tags.js';

const form = document.querySelector('#editor');
const title = document.querySelector('#title');
const source = document.querySelector('#markdown');
const tags = document.querySelector('#tags');
const canvas = document.querySelector('.canvas');
const preview = document.querySelector('#preview');
const status = document.querySelector('#save-status');
const save = document.querySelector('#save');
const shared = document.querySelector('#shared');
const locked = document.querySelector('#locked');
const id = form.dataset.id;
const uploads = [];
tags.content = document.querySelector('#tag-data').textContent;
let dirty = false;
let uploading = false;
let saving = false;
let timer;

function accessHint() {
  if (!shared) return;
  const hint = document.querySelector('#access-hint');
  if (shared.value === 'shared') {
    hint.textContent = locked.checked
      ? 'Members can read shared versions. Only you can unlock this document.'
      : 'All members can edit and restore shared versions.';
  } else {
    hint.textContent = locked.checked
      ? 'Only you can read and unlock this document.'
      : 'Only you can read and edit.';
  }
}
function refresh() {
  const count = source.value.match(/\S+/g)?.length || 0;
  document.querySelector('#words').textContent = count + (count === 1 ? ' word' : ' words');
  if (canvas.dataset.mode !== 'write') preview.content = source.value;
}
function change() {
  dirty = true;
  status.textContent = 'Unsaved changes';
  clearTimeout(timer);
  timer = setTimeout(refresh, 150);
  accessHint();
}
accessHint();
refresh();
form.addEventListener('input', change);
tags.addEventListener('vt-change', change);
window.addEventListener('beforeunload', (event) => {
  if (dirty || uploading) {
    event.preventDefault();
    event.returnValue = true;
  }
});

function mode(view) {
  canvas.dataset.mode = view;
  document.querySelectorAll('[data-view]').forEach((button) => {
    button.setAttribute('aria-pressed', String(button.dataset.view === view));
  });
  refresh();
}
for (const button of document.querySelectorAll('[data-view]')) {
  button.addEventListener('click', () => mode(button.dataset.view));
}

function insert(prefix, fallback = '', suffix = '', replace = false) {
  if (canvas.dataset.mode === 'preview') mode('write');
  const start = source.selectionStart;
  const end = source.selectionEnd;
  const middle = replace ? '' : source.value.slice(start, end) || fallback;
  source.setRangeText(prefix + middle + suffix, start, end, 'end');
  source.focus();
  source.setSelectionRange(start + prefix.length, start + prefix.length + middle.length);
  change();
}
const formats = {
  bold: ['**', 'bold text', '**'],
  italic: ['*', 'italic text', '*'],
  code: ['\x60', 'code', '\x60'],
  link: ['[', 'link text', '](https://)'],
  quote: ['> ', 'Quote'],
  heading: ['## ', 'Heading'],
  bullets: ['- ', 'Item'],
  ordered: ['1. ', 'Item'],
};
function tool(name) {
  if (formats[name]) insert(...formats[name]);
  else if (name === 'phone') addPhonePhoto();
  else document.getElementById(name).click();
}
for (const button of document.querySelectorAll('[data-tool]')) {
  button.addEventListener('click', () => tool(button.dataset.tool));
}
document.addEventListener('keydown', (event) => {
  if (!event.metaKey && !event.ctrlKey) return;
  const key = event.key.toLowerCase();
  if (key === 's') {
    event.preventDefault();
    if (!save.disabled) form.requestSubmit();
  } else if (event.target === source && ['i', 'b'].includes(key)) {
    event.preventDefault();
    tool(key === 'b' ? 'bold' : 'italic');
  }
});

async function addPhonePhoto() {
  if (uploading || saving) return;
  const start = source.selectionStart;
  const end = source.selectionEnd;
  uploading = save.disabled = true;
  try {
    const urls = await photosFromPhone();
    if (urls) {
      uploads.push(...urls);
      const markdown = urls.map((url, i) => {
        const label = urls.length === 1 ? 'Photo' : 'Photo ' + (i + 1);
        return '![' + label + '](' + url + ')';
      }).join('\n\n');
      if (source.value.length - (end - start) + markdown.length > source.maxLength) {
        notify('The photos would exceed the document character limit.', true);
        return;
      }
      source.setSelectionRange(start, end);
      insert(markdown, '', '', true);
      notify(urls.length === 1 ? 'Photo inserted' : urls.length + ' photos inserted');
    }
  } finally {
    uploading = save.disabled = false;
  }
}

async function addFile(file) {
  if (!file || uploading || saving) return;
  uploading = save.disabled = true;
  status.textContent = 'Adding file…';
  try {
    if (/\.(md|markdown)$/i.test(file.name)) {
      if (file.size > 4_000_000) throw new Error('Markdown file is too large.');
      const text = await file.text();
      if (text.length + source.value.length > 1_000_000) throw new Error('Use up to one million characters.');
      if (!title.value) title.value = file.name.replace(/\.(md|markdown)$/i, '');
      insert(text, '', '', true);
    } else {
      if (file.size > 8 * 1024 * 1024) throw new Error('Choose an image up to 8 MB.');
      const data = new FormData();
      data.append('image', file);
      const { url } = await send('/images', 'POST', data);
      uploads.push(url);
      const alt = file.name.replace(/\.[^.]+$/, '').replace(/[\[\]\\\r\n]/g, '') || 'image';
      insert('![' + alt + '](' + url + ')', '', '', true);
    }
  } catch (error) {
    notify(error.message, true);
  } finally {
    uploading = save.disabled = false;
    status.textContent = dirty ? 'Unsaved changes' : '';
  }
}
for (const input of document.querySelectorAll('input[type=file]')) {
  input.addEventListener('change', () => {
    addFile(input.files[0]);
    input.value = '';
  });
}
canvas.addEventListener('dragover', (e) => {
  if (e.dataTransfer.types.includes('Files')) e.preventDefault();
});
canvas.addEventListener('drop', (e) => {
  if (!e.dataTransfer.files.length) return;
  e.preventDefault();
  addFile(e.dataTransfer.files[0]);
});
source.addEventListener('paste', (e) => {
  if (!e.clipboardData.files.length) return;
  e.preventDefault();
  addFile(e.clipboardData.files[0]);
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (saving || uploading) return;
  const values = [...tags.value];
  const pending = tags.shadowRoot.querySelector('[part="input"]')?.value.trim();
  if (pending) values.push(pending);
  const data = {
    title: title.value,
    category: document.querySelector('#category').value,
    content: source.value,
    uploads,
    tags: values,
    version: Number(form.dataset.version),
  };
  if (shared) {
    data.shared = shared.value === 'shared';
    data.locked = locked.checked;
  }
  saving = save.disabled = form.inert = true;
  status.textContent = 'Saving…';
  try {
    const result = await send(id ? '/documents/' + id : '/documents', id ? 'PUT' : 'POST', data);
    dirty = false;
    location.assign(result.url);
  } catch (error) {
    saving = save.disabled = form.inert = false;
    status.textContent = 'Save failed';
    notify(error.message, true);
  }
});
