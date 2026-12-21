import { send } from './app.js';
import '../vendor/vitrine/esm/vt-markdown.js';
import '../vendor/vitrine/esm/vt-tags.js';

const $ = (selector) => document.querySelector(selector);
const items = [];
const commit = $('#commit-import');
const picker = $('#pick-files');
const drop = $('#drop');
const title = $('#item-title');
const preview = $('#item-preview');
const tags = $('#tags');
const status = $('#import-status');
const urlInput = $('#note-url');
const list = $('#queue-list');
tags.options = JSON.parse($('#tag-data').textContent);
let active;
let busy = false;

function message(text, error = false) {
  status.hidden = !text;
  status.textContent = text;
  status.classList.toggle('error', error);
}

function updateButton() {
  commit.disabled = busy || !items.length;
  commit.querySelector('span').textContent = items.length ? 'Import (' + items.length + ')' : 'Import';
  $('#queue-count').textContent = items.length === 1 ? '1 document' : items.length + ' documents';
  $('.queue').hidden = !items.length;
}

async function task(label, fn) {
  if (busy) return;
  busy = $('.import-grid').inert = true;
  updateButton();
  message(label);
  try {
    await fn();
    message('');
  } catch (error) {
    message(error.message, true);
    status.scrollIntoView({ block: 'nearest' });
  } finally {
    busy = $('.import-grid').inert = false;
    updateButton();
  }
}

function show(item) {
  active = item;
  $('.review-empty').hidden = Boolean(item);
  $('.review-body').hidden = !item;
  $('#item-source').textContent = item?.source || '';
  title.value = item?.title || '';
  const content = item?.content || '';
  preview.hidden = !content.trim();
  preview.content = content;
  $('#empty-body').hidden = Boolean(content.trim());
  $('#image-note').hidden = !content.includes('![');
  for (const queued of items) {
    queued.row.querySelector('.choose').setAttribute('aria-pressed', String(queued === item));
  }
  $('.review-body').scrollTop = 0;
  updateButton();
}

function displayTitle(item) {
  const name = item.title.trim() || 'Untitled document';
  item.row.querySelector('.choose span').textContent = name;
  item.row.querySelector('.remove').setAttribute('aria-label', 'Remove ' + name);
}

title.addEventListener('input', () => {
  active.title = title.value;
  displayTitle(active);
});

function suggestedHeading(content) {
  // Skip fenced examples such as shell scripts containing "# comment".
  let fence = '';
  for (const match of content.matchAll(/^ {0,3}([~]{3,}|[\x60]{3,}|#[ \t]+)(.*)$/gm)) {
    const [, marker, text] = match;
    if (fence) {
      if (marker.startsWith(fence) && !text.trim()) fence = '';
    } else if (marker.startsWith('#')) {
      if (text.trim()) return text.replace(/[ \t]+#+[ \t]*$/, '').trim();
    } else {
      fence = marker;
    }
  }
}

function addItems(notes) {
  if (items.length + notes.length > 50) throw new Error('Import up to 50 documents at a time.');
  if (new Blob([...items, ...notes].map((item) => item.content)).size > 8 * 1024 * 1024) {
    throw new Error('Select up to 8 MB of Markdown per batch.');
  }
  for (const { source, content } of notes) {
    if (content.includes('\x00') || (content.length > 1_000_000 && [...content].length > 1_000_000)) {
      throw new Error(source + ' must be UTF-8 Markdown of up to one million characters.');
    }
  }
  for (const note of notes) {
    const heading = suggestedHeading(note.content);
    const fallback = note.source.replace(/\.(md|markdown)$/i, '');
    note.title = [...(heading || fallback || 'Untitled document').slice(0, 360)].slice(0, 180).join('');
    note.row = $('#queued-item').content.firstElementChild.cloneNode(true);
    displayTitle(note);
    note.row.querySelector('.choose').addEventListener('click', () => show(note));
    note.row.querySelector('.remove').addEventListener('click', () => {
      const index = items.indexOf(note);
      items.splice(index, 1);
      note.row.remove();
      show(active === note ? items[index] || items.at(-1) : active);
    });
    items.push(note);
    list.append(note.row);
  }
  show(notes[0]);
  notes[0].row.scrollIntoView({ block: 'nearest' });
}

$('#clear-queue').addEventListener('click', () => {
  items.length = 0;
  list.replaceChildren();
  show(null);
  message('');
});
for (const tab of document.querySelectorAll('.source-switch button')) {
  tab.addEventListener('click', () => {
    for (const button of document.querySelectorAll('.source-switch button')) {
      button.setAttribute('aria-pressed', String(button === tab));
      document.getElementById(button.getAttribute('aria-controls')).hidden = button !== tab;
    }
    message('');
    if (!$('#remote-note').hidden) urlInput.focus();
  });
}

function readFiles(files) {
  if (!files.length) return;
  task('Reading Markdown…', async () => {
    if (items.length + files.length > 50) throw new Error('Import up to 50 files at once.');
    if (files.reduce((sum, file) => sum + file.size, 0) > 8 * 1024 * 1024) {
      throw new Error('Select up to 8 MB of Markdown per batch.');
    }
    const notes = [];
    for (const file of files) {
      if (!/\.(md|markdown)$/i.test(file.name)) throw new Error(file.name + ' is not a Markdown file.');
      let content;
      try {
        content = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      } catch {
        throw new Error('Cannot read ' + file.name + ' as UTF-8 Markdown.');
      }
      notes.push({ source: file.name, content });
    }
    addItems(notes);
  });
}
drop.addEventListener('click', () => picker.click());
picker.addEventListener('change', () => {
  readFiles([...picker.files]);
  picker.value = '';
});
drop.addEventListener('dragover', (event) => {
  event.preventDefault();
  drop.classList.add('over');
});
drop.addEventListener('dragleave', () => drop.classList.remove('over'));
drop.addEventListener('drop', (event) => {
  event.preventDefault();
  drop.classList.remove('over');
  readFiles([...event.dataTransfer.files]);
});

$('#remote-note').addEventListener('submit', (event) => {
  event.preventDefault();
  task('Loading HedgeDoc note…', async () => {
    const url = urlInput.value.trim();
    const { content } = await send('/import/hedgedoc', 'POST', { url });
    const source = new URL(url).pathname
      .replace(/\/(download|publish|slide)\/?$/, '')
      .split('/')
      .filter(Boolean)
      .at(-1);
    addItems([{ source: decodeURIComponent(source), content }]);
    urlInput.value = '';
  });
});
commit.addEventListener('click', () => {
  const missing = items.find((item) => !item.title.trim());
  if (missing) {
    show(missing);
    title.focus();
    message('Give each document a title.', true);
    return;
  }
  task('Importing documents…', async () => {
    const values = [...tags.value];
    const pending = tags.shadowRoot.querySelector('[part="input"]')?.value.trim();
    if (pending) values.push(pending);
    const data = {
      documents: items.map(({ title, content }) => ({ title, content })),
      category: $('#target-category').value,
      tags: values,
    };
    if (new Blob([JSON.stringify(data)]).size > 9 * 1024 * 1024) {
      throw new Error('The batch exceeds the request size limit. Import fewer documents at once.');
    }
    const result = await send('/import', 'POST', data);
    items.length = 0;
    location.assign(result.url);
  });
});
