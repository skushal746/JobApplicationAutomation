import { useState } from 'react';
import { STATUSES } from '../api.js';

const EMPTY = {
  company: '',
  role_title: '',
  location: '',
  job_url: '',
  status: 'Applied',
  applied_on: '',
  notes: '',
};

function toForm(app) {
  if (!app) return EMPTY;
  return {
    company: app.company ?? '',
    role_title: app.role_title ?? '',
    location: app.location ?? '',
    job_url: app.job_url ?? '',
    status: app.status ?? 'Applied',
    applied_on: app.applied_on ?? '',
    notes: app.notes ?? '',
  };
}

export default function ApplicationForm({ initial, onSave, onCancel }) {
  const [form, setForm] = useState(() => toForm(initial));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    setSaving(true);
    const payload = {
      company: form.company.trim(),
      role_title: form.role_title.trim(),
      location: form.location.trim() || null,
      job_url: form.job_url.trim() || null,
      status: form.status,
      applied_on: form.applied_on || null,
      notes: form.notes.trim() || null,
    };
    try {
      await onSave(payload);
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  };

  return (
    <div className="overlay" onClick={onCancel}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="form-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="form-title">{initial ? 'Edit application' : 'New application'}</h2>

        <form onSubmit={submit} className="form-grid">
          <label>
            Company *
            <input required value={form.company} onChange={set('company')} maxLength={200} />
          </label>
          <label>
            Role *
            <input required value={form.role_title} onChange={set('role_title')} maxLength={200} />
          </label>
          <label>
            Location
            <input value={form.location} onChange={set('location')} maxLength={200} />
          </label>
          <label>
            Status
            <select value={form.status} onChange={set('status')}>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>
          <label>
            Applied on
            <input type="date" value={form.applied_on} onChange={set('applied_on')} />
          </label>
          <label>
            Job link
            <input type="url" value={form.job_url} onChange={set('job_url')} maxLength={500} />
          </label>
          <label className="full">
            Notes
            <textarea rows={4} value={form.notes} onChange={set('notes')} />
          </label>

          {error && (
            <div className="alert full" role="alert">
              {error}
            </div>
          )}

          <div className="form-actions full">
            <button type="button" className="btn" onClick={onCancel} disabled={saving}>
              Cancel
            </button>
            <button type="submit" className="btn primary" disabled={saving}>
              {saving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
