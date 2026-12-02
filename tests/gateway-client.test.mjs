import test from 'node:test';
import assert from 'node:assert/strict';

import {
  checkGatewayHealth,
  normalizeGatewayUrl,
  pollSeparationJob,
  submitSeparationJob,
} from '../src/gateway-client.js';

test('normalizeGatewayUrl trims spaces and trailing slashes', () => {
  assert.equal(normalizeGatewayUrl('  https://abc.trycloudflare.com///  '), 'https://abc.trycloudflare.com');
  assert.equal(normalizeGatewayUrl(''), '');
});

test('submitSeparationJob posts FormData and returns queued job', async () => {
  let calledUrl = '';
  let calledMethod = '';
  let sentForm = null;

  const fakeFetch = async (url, init) => {
    calledUrl = url;
    calledMethod = init.method;
    sentForm = init.body;
    return {
      ok: true,
      json: async () => ({
        ok: true,
        job: { id: 'job-123', status: 'queued', progress: 5, title: '擱淺' },
      }),
    };
  };

  const fakeFile = new Blob(['audio-bytes'], { type: 'audio/mpeg' });
  const job = await submitSeparationJob({
    gatewayUrl: 'https://demo.trycloudflare.com/',
    file: fakeFile,
    title: '擱淺',
    lyricsMode: 'auto',
    fetchImpl: fakeFetch,
  });

  assert.equal(calledUrl, 'https://demo.trycloudflare.com/jobs/separate');
  assert.equal(calledMethod, 'POST');
  assert.ok(sentForm instanceof FormData);
  assert.equal(sentForm.get('title'), '擱淺');
  assert.equal(sentForm.get('lyrics_mode'), 'auto');
  assert.equal(job.id, 'job-123');
  assert.equal(job.status, 'queued');
});

test('pollSeparationJob and checkGatewayHealth return expected payloads', async () => {
  const fakeFetch = async (url) => {
    if (url.endsWith('/health')) {
      return { ok: true, json: async () => ({ ok: true, service: 'pitchlab-gateway' }) };
    }
    if (url.endsWith('/jobs/job-123')) {
      return {
        ok: true,
        json: async () => ({ ok: true, job: { id: 'job-123', status: 'completed', progress: 100 } }),
      };
    }
    return { ok: false, status: 404, statusText: 'Not Found' };
  };

  const h = await checkGatewayHealth({ gatewayUrl: 'https://demo.trycloudflare.com', fetchImpl: fakeFetch });
  assert.equal(h.ok, true);

  const j = await pollSeparationJob({
    gatewayUrl: 'https://demo.trycloudflare.com',
    jobId: 'job-123',
    fetchImpl: fakeFetch,
  });
  assert.equal(j.status, 'completed');
  assert.equal(j.progress, 100);
});
