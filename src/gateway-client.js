export function normalizeGatewayUrl(rawUrl) {
  return String(rawUrl || '')
    .trim()
    .replace(/\/+$/, '');
}

export async function checkGatewayHealth({ gatewayUrl, fetchImpl = fetch }) {
  const base = normalizeGatewayUrl(gatewayUrl);
  if (!base) {
    throw new Error('請先貼上 Colab 背景閘道網址');
  }
  const res = await fetchImpl(`${base}/health`, { method: 'GET' });
  if (!res.ok) {
    throw new Error(`閘道連線失敗 (${res.status})`);
  }
  const json = await res.json();
  if (!json || !json.ok) {
    throw new Error('閘道回應格式不符');
  }
  return json;
}

export async function submitSeparationJob({
  gatewayUrl,
  file,
  title = '',
  artist = '',
  lyricsMode = 'auto',
  fetchImpl = fetch,
}) {
  const base = normalizeGatewayUrl(gatewayUrl);
  if (!base) {
    throw new Error('請先貼上 Colab 背景閘道網址');
  }
  if (!file) {
    throw new Error('未選擇音檔');
  }

  const form = new FormData();
  form.append('file', file);
  form.append('title', title || '');
  form.append('artist', artist || '');
  form.append('lyrics_mode', lyricsMode || 'auto');

  const res = await fetchImpl(`${base}/jobs/separate`, {
    method: 'POST',
    body: form,
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => '');
    throw new Error(`送出背景分軌失敗 (${res.status}): ${detail || res.statusText}`);
  }
  const json = await res.json();
  if (!json || !json.ok || !json.job) {
    throw new Error(json?.detail || '閘道未回傳任務資訊');
  }
  return json.job;
}

export async function pollSeparationJob({ gatewayUrl, jobId, fetchImpl = fetch }) {
  const base = normalizeGatewayUrl(gatewayUrl);
  if (!base || !jobId) {
    throw new Error('缺少閘道網址或任務 ID');
  }
  const res = await fetchImpl(`${base}/jobs/${encodeURIComponent(jobId)}`, {
    method: 'GET',
  });
  if (!res.ok) {
    throw new Error(`查詢背景任務失敗 (${res.status})`);
  }
  const json = await res.json();
  if (!json || !json.ok || !json.job) {
    throw new Error('任務狀態格式不符');
  }
  return json.job;
}
