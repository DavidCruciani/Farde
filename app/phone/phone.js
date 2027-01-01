const token = location.hash.slice(1);
history.replaceState(null, '', location.pathname);
const camera = document.querySelector('#camera');
const library = document.querySelector('#library');
const limit = Number(library.dataset.limit);
const take = document.querySelector('#take');
const choose = document.querySelector('#choose');
const send = document.querySelector('#send');
const previews = document.querySelector('#previews');
const statusText = document.querySelector('#status');
let selection = [];

function busy(value) {
  take.disabled = choose.disabled = send.disabled = value;
  for (const button of previews.querySelectorAll('button')) button.disabled = value;
}

function review() {
  const count = selection.length;
  previews.hidden = send.hidden = !count;
  take.classList.toggle('primary', !count);
  take.textContent = selection[0]?.camera ? 'Retake photo' : 'Take a photo';
  choose.textContent = count && !selection[0].camera ? 'Change selection' : 'Choose from library';
  send.textContent = count === 1 ? 'Send photo' : 'Send ' + count + ' photos';
  statusText.textContent = count > 1 ? 'Photos will be inserted in the order shown.'
    : count ? 'Send this photo to your draft?' : 'Take a photo or choose from your library.';
  previews.replaceChildren();
  selection.forEach(({ preview }, index) => {
    const item = document.createElement('li');
    preview.setAttribute('aria-label', 'Photo ' + (index + 1));
    item.append(preview);
    if (count > 1) {
      const remove = document.createElement('button');
      remove.textContent = '×';
      remove.setAttribute('aria-label', 'Remove photo ' + (index + 1));
      remove.onclick = () => {
        selection.splice(index, 1);
        review();
      };
      item.append(remove);
    }
    previews.append(item);
  });
}

function resize(image, width, height, longest) {
  const scale = Math.min(1, longest / Math.max(width, height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas;
}

async function prepare(file, batch) {
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = resize(image, image.naturalWidth, image.naturalHeight, 2560);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.9));
    if (!blob || blob.size > 8 * 1024 * 1024) throw new Error('Try a smaller photo.');
    if (!batch) return { blob, preview: canvas };
    // Retain only compressed data and a thumbnail for each library photo.
    const preview = resize(canvas, canvas.width, canvas.height, 640);
    canvas.width = 0;
    return { blob, preview };
  } finally {
    URL.revokeObjectURL(url);
  }
}

if (token) busy(false);
else statusText.textContent = 'Scan the QR code in the Farde editor to start.';

take.onclick = () => camera.click();
choose.onclick = () => library.click();
camera.onchange = library.onchange = async ({ target }) => {
  const files = Array.from(target.files);
  target.value = '';
  if (!files.length) return;
  if (files.length > limit) {
    statusText.textContent = 'Choose up to ' + limit + ' photos at once.';
    return;
  }
  busy(true);
  const next = [];
  try {
    for (const file of files) {
      statusText.textContent = 'Preparing photo ' + (next.length + 1) + ' of ' + files.length + '…';
      const photo = await prepare(file, files.length > 1);
      next.push({ ...photo, camera: target === camera });
    }
    selection = next;
    review();
    previews.scrollTop = 0;
  } catch {
    statusText.textContent = 'Cannot open photo ' + (next.length + 1) + '. Choose a different image or a smaller JPEG.';
  } finally {
    busy(false);
  }
};

send.onclick = async () => {
  busy(true);
  const count = selection.length;
  statusText.textContent = count === 1 ? 'Sending photo…' : 'Sending ' + count + ' photos…';
  try {
    let body = selection[0].blob;
    if (count > 1) {
      body = new FormData();
      selection.forEach(({ blob }, index) => body.append('photo', blob, 'photo-' + (index + 1) + '.jpg'));
    }
    const response = await fetch('/photo', {
      method: 'POST',
      headers: { 'X-Photo-Token': token },
      credentials: 'omit',
      body,
    });
    if (!response.ok) throw new Error((await response.json()).error);
    take.hidden = choose.hidden = send.hidden = previews.hidden = true;
    previews.replaceChildren();
    selection = [];
    document.querySelector('h1').textContent = count === 1 ? 'Photo sent' : count + ' photos sent';
    statusText.textContent = 'Return to the editor to review and save your draft. You can close this tab.';
  } catch (error) {
    statusText.textContent = error instanceof TypeError
      ? 'Connection lost. Check the editor and scan a new code if needed.'
      : error.message;
    busy(false);
  }
};
