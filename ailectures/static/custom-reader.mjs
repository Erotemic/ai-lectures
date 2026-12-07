import { api, post, el, lectureURL } from './api.mjs';

const endpoint = '/api/library/custom-readings';
const action = (text, handler, attrs = {}) => el('button', {
  type: 'button', text, ...attrs, onclick: async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try { await handler(); }
    finally { button.disabled = false; }
  },
});
const contexts = new WeakMap();

// Refresh only the history. Polling never replaces the paste form or its text.
export async function refreshCustomHistory(main) {
  const ctx = contexts.get(main);
  if (!ctx?.history.isConnected || ctx.loading) return;
  ctx.loading = true;
  try {
    const { readings } = await api(endpoint);
    if (!ctx.history.isConnected) return;
    const signature = JSON.stringify(readings);
    if (signature === ctx.signature) return;
    ctx.signature = signature;
    ctx.history.replaceChildren(...(readings.length ? readings.map(row => {
      const label = row.complete ? 'Complete recording available' : row.partial ? 'Partial published audio' : 'Text saved';
      const created = new Date(row.created_at).toLocaleString();
      return el('article', {class: 'section custom-reading'},
        el('h3', {}, el('a', {href: lectureURL(row.id), 'data-nav': '', text: row.title})),
        el('p', {class: 'muted', text: `${row.words.toLocaleString()} words · about ${row.estimated_minutes} min · ${created}`}),
        el('p', {text: label + (row.active_jobs ? ` · ${row.active_jobs} active generation request${row.active_jobs === 1 ? '' : 's'}` : '')}),
        el('div', {class: 'actions'},
          action('Open & listen', () => ctx.navigate(lectureURL(row.id), true).catch(e => ctx.message(e.message))),
          action('Export pack', async () => {
            try {
              const result = await post('/api/library/exports', {pack_id: row.pack_id});
              const a = el('a', {href: result.url, download: result.filename});
              document.body.append(a); a.click(); a.remove();
              ctx.message('Exported a portable pack with the published audio available at export time. Nothing was installed in the official library.');
            } catch (e) { ctx.message(e.message); }
          }),
          action('Discard', async () => {
            if (!window.confirm('Remove this reading from custom history and stop its generation? Retained releases and cache bytes are not securely erased.')) return;
            try {
              await api(endpoint + '/' + encodeURIComponent(row.id), {method: 'DELETE'});
              if (ctx.player.row?.id === row.id) ctx.player.clear();
              ctx.signature = null;
              await ctx.refresh(); await refreshCustomHistory(main);
              ctx.message('Reading removed from history.');
            } catch (e) { ctx.message(e.message); }
          }),
        ));
    }) : [el('p', {class: 'muted', text: 'No saved custom readings yet.'})]));
  } finally { ctx.loading = false; }
}

export async function renderCustomReader(main, context) {
  const heading = el('h1', {text: 'Custom reader'});
  const name = el('input', {type: 'text', maxlength: 200, placeholder: 'Optional title', id: 'custom-reader-title'});
  const text = el('textarea', {id: 'custom-reader-text', rows: 14, required: true, placeholder: 'Paste the text you want to hear…'});
  const voice = el('select', {'aria-label': 'Voice profile'}, el('option', {value: '', text: 'Server default voice'}));
  const counter = el('p', {class: 'muted', text: 'Up to 2 MiB of plain text.'});
  const status = el('p', {role: 'status', class: 'muted'});
  const submit = el('button', {type: 'submit', class: 'primary', text: 'Save & listen'});
  const save = el('button', {type: 'submit', text: 'Save for later'});
  text.addEventListener('input', () => {
    const words = text.value.trim().split(/\s+/).filter(Boolean).length;
    counter.textContent = `${words.toLocaleString()} words · about ${Math.round(words / 145)} min · 2 MiB text limit`;
  });
  let submitting = false;
  const form = el('form', {class: 'section custom-reader-form', onsubmit: async event => {
    event.preventDefault();
    if (submitting) return;
    submitting = true; submit.disabled = save.disabled = true;
    try {
      status.textContent = 'Saving reading…';
      const result = await post(endpoint, {title: name.value, text: text.value});
      const narrator = voice.value;
      const url = lectureURL(result.id) + (narrator ? '?' + new URLSearchParams({narrator}) : '');
      text.value = ''; name.value = ''; // Only after the durable save succeeds.
      await context.refresh();
      await context.navigate(url, event.submitter !== save);
    } catch (e) { status.textContent = e.message; }
    finally { submitting = false; submit.disabled = save.disabled = false; }
  }}, el('label', {}, 'Title', name), el('label', {}, 'Text to read', text), counter,
  el('label', {}, 'Voice', voice), el('div', {class: 'actions'}, submit, save), status);
  const history = el('div', {class: 'custom-reading-history'});
  const ctx = {...context, history}; contexts.set(main, ctx);
  main.replaceChildren(heading, el('p', {class: 'intro', text: 'Paste plain text, choose a voice, and start listening. The server saves the reading and generated audio in a separate custom workspace, not in official content packs.'}),
    el('p', {class: 'muted', text: 'This server has no private login for custom readings; other people with access to the server can open them. Text is sent to the configured speech service when audio is generated.'}),
    form, el('h2', {text: 'Saved readings'}), history);
  const profiles = api('/api/library/production?probe=0').then(data => {
    if (!form.isConnected) return;
    for (const profile of data.profiles || []) {
      if (!profile.available) continue;
      voice.append(el('option', {value: 'profile:' + profile.id, text: profile.label}));
    }
    if (data.default_profile && [...voice.options].some(o => o.value === 'profile:' + data.default_profile)) voice.value = 'profile:' + data.default_profile;
    if (!data.tools_available) {
      status.textContent = data.error || 'No speech backend is configured. You can save text for later.';
      submit.disabled = true;
    }
  }).catch(e => { if (form.isConnected) status.textContent = e.message; });
  await refreshCustomHistory(main);
  // Voice discovery need not delay displaying history or typing.
  void profiles;
}
