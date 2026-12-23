// Transport. The rest of the client only sees this surface:
//   meta() createSession(body) act(sessionId, action) preview(sessionId, path)
//   replays() replay(id, view, from) liveList() live(id, view, from) pairs() fork(body)
// Live = same-origin HTTP (docs/contract.md section 9). ?mock=1 swaps in js/mock/api.js.

async function request(method, path, body) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new Error(`Cannot reach the server (${method} ${path}). Is it running? Add ?mock=1 for the offline demo.`);
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (err) { data = null; }
  if (!res.ok) throw new Error((data && (data.error || data.message)) || `${method} ${path} failed with ${res.status}`);
  return data;
}

export function createLiveApi(base = '/api') {
  const id = encodeURIComponent;
  return {
    meta: () => request('GET', `${base}/meta`),
    createSession: (body) => request('POST', `${base}/session`, body),
    act: (sessionId, action) => request('POST', `${base}/session/${id(sessionId)}/act`, action),
    preview: (sessionId, path) => request('POST', `${base}/session/${id(sessionId)}/preview`, { path }),
    replays: () => request('GET', `${base}/replays`),
    replay: (replayId, view = 'spectator', from = 0) => request('GET', `${base}/replays/${id(replayId)}?view=${id(view)}&from=${from}`),
    liveList: () => request('GET', `${base}/live`),
    live: (liveId, view = 'spectator', from = 0) => request('GET', `${base}/live/${id(liveId)}?view=${id(view)}&from=${from}`),
    pairs: () => request('GET', `${base}/pairs`),
    fork: (body) => request('POST', `${base}/fork`, body),
  };
}

export async function createApi() {
  const mock = new URLSearchParams(window.location.search).get('mock') === '1';
  if (mock) {
    const mod = await import('./mock/api.js');
    return { api: mod.createMockApi(), mock: true };
  }
  return { api: createLiveApi(), mock: false };
}
