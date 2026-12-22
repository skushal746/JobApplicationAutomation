import { useCallback, useEffect, useState } from 'react';
import { api, documentsApi, STATUSES } from './api.js';
import StatsBar from './components/StatsBar.jsx';
import ApplicationTable from './components/ApplicationTable.jsx';
import ApplicationForm from './components/ApplicationForm.jsx';
import ConfirmDialog from './components/ConfirmDialog.jsx';
import DocumentsPanel from './components/DocumentsPanel.jsx';

const EMPTY_STATS = { total: 0, by_status: {} };

export default function App() {
  const [tab, setTab] = useState('applications');
  const [items, setItems] = useState([]);
  const [stats, setStats] = useState(EMPTY_STATS);
  const [filter, setFilter] = useState({ status: '', q: '' });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [docsByApp, setDocsByApp] = useState({});

  const refresh = useCallback(async () => {
    try {
      const [list, summary, docs] = await Promise.all([api.list(filter), api.stats(), documentsApi.list()]);
      setItems(list);
      setStats(summary);
      // Documents are newest first, so the first one seen for each application is its latest set.
      const latest = {};
      for (const doc of docs) {
        if (doc.application_id != null && !(doc.application_id in latest)) latest[doc.application_id] = doc;
      }
      setDocsByApp(latest);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [filter]);

  // Debounce so typing in the search box does not fire a request per keystroke.
  useEffect(() => {
    if (tab !== 'applications') return undefined;
    const timer = setTimeout(refresh, 250);
    return () => clearTimeout(timer);
  }, [refresh, tab]);

  const openNew = () => {
    setEditing(null);
    setFormOpen(true);
  };

  const openEdit = (app) => {
    setEditing(app);
    setFormOpen(true);
  };

  const closeForm = () => {
    setFormOpen(false);
    setEditing(null);
  };

  const handleSave = async (payload) => {
    if (editing) {
      await api.update(editing.id, payload);
    } else {
      await api.create(payload);
    }
    closeForm();
    await refresh();
  };

  const [pendingDelete, setPendingDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const confirmDelete = async () => {
    setDeleting(true);
    try {
      await api.remove(pendingDelete.id);
      setPendingDelete(null);
      await refresh();
    } catch (err) {
      setError(err.message);
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  };

  const handleStatusChange = async (app, status) => {
    try {
      await api.update(app.id, { status });
      await refresh();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-actions">
          <h1>Application Manager</h1>
          <nav className="tabs">
            <button
              type="button"
              className={`tab${tab === 'applications' ? ' active' : ''}`}
              onClick={() => setTab('applications')}
            >
              Applications
            </button>
            <button
              type="button"
              className={`tab${tab === 'documents' ? ' active' : ''}`}
              onClick={() => setTab('documents')}
            >
              Resume &amp; cover letter
            </button>
          </nav>
        </div>
        {tab === 'applications' && (
          <button className="btn primary" onClick={openNew}>
            + New application
          </button>
        )}
      </header>

      <main>
        {tab === 'documents' ? (
          <DocumentsPanel />
        ) : (
          <>
            <StatsBar
              stats={stats}
              activeStatus={filter.status}
              onSelect={(status) => setFilter((f) => ({ ...f, status }))}
            />

            <div className="toolbar">
              <input
                type="search"
                placeholder="Search company or role…"
                value={filter.q}
                onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))}
              />
              <select
                value={filter.status}
                onChange={(e) => setFilter((f) => ({ ...f, status: e.target.value }))}
              >
                <option value="">All statuses</option>
                {STATUSES.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            {error && (
              <div className="alert" role="alert">
                {error}
              </div>
            )}

            {loading ? (
              <p className="muted">Loading…</p>
            ) : (
              <ApplicationTable
                items={items}
                docsByApp={docsByApp}
                onEdit={openEdit}
                onDelete={setPendingDelete}
                onStatusChange={handleStatusChange}
              />
            )}
          </>
        )}
      </main>

      {formOpen && <ApplicationForm initial={editing} onSave={handleSave} onCancel={closeForm} />}
      {pendingDelete && (
        <ConfirmDialog
          title="Delete this application?"
          busy={deleting}
          onConfirm={confirmDelete}
          onCancel={() => setPendingDelete(null)}
        >
          <p>
            <strong>{pendingDelete.company}</strong> — {pendingDelete.role_title}
          </p>
          <p>
            The application is removed from your tracker. Resume and cover letter sets generated for it are
            kept and unlinked, so they stay under Generated documents.
          </p>
        </ConfirmDialog>
      )}
    </div>
  );
}
