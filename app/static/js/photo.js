import { send } from './app.js';

const dialog = document.querySelector('#photo-dialog');
const code = dialog.querySelector('canvas');
const status = dialog.querySelector('[role=status]');
const retry = dialog.querySelector('.primary');

function draw(matrix) {
  code.width = code.height = matrix.length * 8;
  const ctx = code.getContext('2d');
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, code.width, code.height);
  ctx.fillStyle = '#192238';
  matrix.forEach((row, y) => row.forEach((dark, x) => {
    if (dark) ctx.fillRect(x * 8, y * 8, 8, 8);
  }));
  code.hidden = false;
}

function revoke(path) {
  // Closing a tab should also stop the listener. Expiry covers lost connections.
  fetch(path, {
    method: 'DELETE',
    keepalive: true,
    headers: { 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
  }).catch(() => {});
}

export function photosFromPhone() {
  let path;
  let timer;
  let photos;
  let closed = false;

  function stop() {
    clearTimeout(timer);
    if (path) revoke(path);
    path = null;
    code.hidden = true;
  }

  function failed(error) {
    stop();
    status.textContent = error.message;
    retry.hidden = false;
  }

  async function poll(host, deadline) {
    const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    const clock = Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0');
    status.textContent = host + ' · Expires in ' + clock;
    try {
      const { url, urls } = await send(path, 'GET');
      if (!dialog.open || closed) return;
      if (url || urls?.length) {
        photos = urls || [url];
        dialog.close();
        return;
      }
    } catch (error) {
      if (closed) return;
      if (!(error instanceof TypeError) || !left) return failed(error);
      status.textContent = 'Reconnecting…';
    }
    timer = setTimeout(poll, 1000, host, deadline);
  }

  async function start() {
    retry.hidden = true;
    status.textContent = 'Creating a one-time QR code…';
    try {
      const transfer = await send('/photos', 'POST', {});
      path = '/photos/' + transfer.id;
      if (closed) return stop();
      draw(transfer.qr);
      poll(transfer.host, Date.now() + transfer.seconds * 1000);
    } catch (error) {
      if (!closed) failed(error);
    }
  }

  return new Promise((resolve) => {
    function close() {
      closed = true;
      stop();
      window.removeEventListener('pagehide', close);
      dialog.removeEventListener('close', close);
      retry.removeEventListener('click', start);
      dialog.close();
      resolve(photos);
    }
    window.addEventListener('pagehide', close);
    dialog.addEventListener('close', close);
    retry.addEventListener('click', start);
    dialog.showModal();
    start();
  });
}
