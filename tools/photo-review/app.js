const $ = id => document.getElementById(id);
let state = { photos: [], groups: [], comparisons: [] };
let selected = [];
let limit = 30;
let busy = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action) {
  const node = element('button', text);
  node.type = 'button';
  node.addEventListener('click', () => run(action));
  return node;
}

async function run(action) {
  try {
    await action();
  } catch (error) {
    $('status').textContent = error.message;
  }
}

async function request(path, data) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Request failed');
  return result;
}

async function refresh() {
  const response = await fetch('/api/state');
  if (!response.ok) throw new Error('Could not load photos');
  state = await response.json();
  render();
}

async function importFiles(files) {
  if (busy) return;
  busy = true;
  try {
    for (const file of files) {
      $('status').textContent = 'Importing ' + file.name + '…';
      const response = await fetch('/api/import', { method: 'POST', body: file });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Import failed');
      $('status').textContent = file.name + ': ' + result.added + ' added, '
        + result.duplicates + ' duplicates, ' + result.skipped + ' skipped.';
      await refresh();
    }
  } finally {
    busy = false;
    $('files').value = '';
  }
}

function toggleSelected(id) {
  if (selected.includes(id)) selected = selected.filter(key => key !== id);
  else {
    if (selected.length === 2) throw new Error('Clear one comparison photo before choosing another.');
    selected.push(id);
  }
  render();
}

function card(photo, choosing = false) {
  const box = element('article', undefined, 'photo');
  const imageButton = button('', () => {
    $('large').src = '/photo/' + photo.id;
    $('caption').textContent = photo.name;
    $('preview').showModal();
  });
  imageButton.className = 'image';
  imageButton.setAttribute('aria-label', 'Preview ' + photo.name);
  const image = element('img');
  image.src = '/thumb/' + photo.id;
  image.alt = photo.name;
  image.loading = 'lazy';
  imageButton.append(image);
  box.append(imageButton, element('p', photo.name, 'name'));
  const actions = element('div', undefined, 'actions');
  const favourite = button(photo.favourite === 1 ? 'Favourite ✓' : 'Mark favourite', async () => {
    await request('/api/favourite', { id: photo.id, value: photo.favourite === 1 ? null : 1 });
    await refresh();
  });
  favourite.setAttribute('aria-pressed', String(photo.favourite === 1));
  actions.append(favourite);
  if (choosing) {
    actions.append(button('Prefer this photo', async () => {
      await request('/api/compare', { first: selected[0], second: selected[1], winner: photo.id });
      selected = [];
      $('status').textContent = 'Comparison saved.';
      await refresh();
    }));
  } else {
    const pick = button(selected.includes(photo.id) ? 'Remove from compare' : 'Compare', () => toggleSelected(photo.id));
    pick.setAttribute('aria-pressed', String(selected.includes(photo.id)));
    actions.append(pick);
  }
  box.append(actions);
  return box;
}

function render() {
  const lookup = new Map(state.photos.map(photo => [photo.id, photo]));
  const groupCount = state.groups.filter(group => group.length > 1).length;
  $('counts').textContent = state.photos.length + ' photos · '
    + state.photos.filter(photo => photo.favourite === 1).length + ' favourites · '
    + groupCount + ' similar groups · ' + state.comparisons.length + ' comparisons';
  $('compare').hidden = selected.length === 0;
  const pair = $('pair');
  pair.replaceChildren();
  selected.forEach(id => pair.append(card(lookup.get(id), selected.length === 2)));
  if (selected.length === 1) pair.append(element('p', 'Choose a second photo to compare.'));
  if (selected.length === 2) {
    const saved = state.comparisons.find(c => [c.first, c.second].every(id => selected.includes(id)));
    if (saved) pair.append(element('p', 'Previous choice: ' + lookup.get(saved.winner).name));
  }
  const filter = $('filter').value;
  let groups;
  if (filter === 'groups') groups = state.groups.filter(group => group.length > 1);
  else groups = state.photos.filter(photo => filter !== 'unknown' || !photo.captured).map(photo => [photo.id]);
  const results = $('results');
  results.replaceChildren();
  if (!groups.length) {
    results.append(element('p', filter === 'groups'
      ? 'No similar groups found yet. Use All photos to compare photos manually.'
      : 'No photos to show.'));
  }
  groups.slice(0, limit).forEach((group, index) => {
    const section = element('section', undefined, 'group');
    if (group.length > 1) {
      const date = lookup.get(group[0]).captured;
      section.append(element('h2', 'Similar group ' + (index + 1) + (date ? ' · ' + date.replace('T', ' ') : '')));
    }
    const grid = element('div', undefined, 'photos');
    group.forEach(id => grid.append(card(lookup.get(id))));
    section.append(grid);
    results.append(section);
  });
  $('more').hidden = groups.length <= limit;
}

$('files').addEventListener('change', event => run(() => importFiles([...event.target.files])));
for (const name of ['dragenter', 'dragover', 'dragleave', 'drop']) {
  $('drop').addEventListener(name, event => {
    event.preventDefault();
    $('drop').classList.toggle('drag', name === 'dragenter' || name === 'dragover');
    if (name === 'drop') run(() => importFiles([...event.dataTransfer.files]));
  });
}
$('filter').addEventListener('change', () => { limit = 30; render(); });
$('more').addEventListener('click', () => { limit += 30; render(); });
$('clear').addEventListener('click', () => { selected = []; render(); });
$('close').addEventListener('click', () => $('preview').close());
$('preview').addEventListener('close', () => $('large').removeAttribute('src'));
run(refresh);
