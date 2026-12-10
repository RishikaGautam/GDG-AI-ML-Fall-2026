async function request(path, init) {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
    throw new Error(`Server error ${res.status}: ${detail}`);
  }
  return res.json();
}

export const getInfo = () => request("/api/info");

export function score(pcm, { win = 3, hop = 1 } = {}) {
  return request(`/api/score?win=${win}&hop=${hop}`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: pcm.buffer.slice(pcm.byteOffset, pcm.byteOffset + pcm.byteLength),
  });
}
