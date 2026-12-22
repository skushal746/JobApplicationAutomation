const BASE = import.meta.env.VITE_API_BASE ?? '/api';

export const STATUSES = ['Wishlist', 'Applied', 'Interview', 'Offer', 'Rejected', 'Withdrawn'];

async function readResponse(response) {
  if (response.status === 204) return null;

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    let message = `Request failed (${response.status})`;
    if (Array.isArray(detail)) {
      message = detail.map((d) => `${d.loc?.at(-1) ?? 'field'}: ${d.msg}`).join('; ');
    } else if (typeof detail === 'string') {
      message = detail;
    }
    throw new Error(message);
  }
  return data;
}

async function request(path, options = {}) {
  const response = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  });
  return readResponse(response);
}

export const api = {
  list({ status = '', q = '' } = {}) {
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    if (q.trim()) params.set('q', q.trim());
    const qs = params.toString();
    return request(`/applications${qs ? `?${qs}` : ''}`);
  },
  stats: () => request('/applications/stats'),
  create: (body) => request('/applications', { method: 'POST', body: JSON.stringify(body) }),
  update: (id, body) => request(`/applications/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  remove: (id) => request(`/applications/${id}`, { method: 'DELETE' }),
};

export const documentsApi = {
  list: () => request('/documents'),
  create: (body) => request('/documents', { method: 'POST', body: JSON.stringify(body) }),
  createBatch: (body) => request('/documents/batch', { method: 'POST', body: JSON.stringify(body) }),
  generate: (id, job_description) =>
    request(`/documents/${id}/generate`, { method: 'POST', body: JSON.stringify({ job_description }) }),
  remove: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  details: (id) => request(`/documents/${id}/details`),
  downloadUrl: (id, kind) => `${BASE}/documents/${id}/${kind}`,
};
