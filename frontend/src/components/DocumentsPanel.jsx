import { Fragment, useEffect, useState } from 'react';
import { api, documentsApi } from '../api.js';
import ConfirmDialog from './ConfirmDialog.jsx';
import DocumentDetails from './DocumentDetails.jsx';

const POLL_MS = 2000;
const RESUME_CHOICES = ['resume', 'resume1'];

let nextRowId = 1;
const newRow = (url = '') => ({ id: nextRowId++, url, resume: 'resume' });

function linkedLabel(doc, applications) {
  const linked = applications.find((a) => a.id === doc.application_id);
  return linked ? `${linked.company} — ${linked.role_title} (${linked.status})` : 'Not linked';
}

function StatusBadge({ status }) {
  return <span className={`status-badge status-${status.toLowerCase()}`}>{status}</span>;
}

export default function DocumentsPanel() {
  const [docs, setDocs] = useState([]);
  const [applications, setApplications] = useState([]);
  const [openId, setOpenId] = useState(null);
  const [rows, setRows] = useState([newRow()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  const filledRows = rows.filter((r) => r.url.trim());
  const hasPending = docs.some((d) => d.status === 'IN_PROGRESS');

  const load = async () => {
    try {
      const [docList, appList] = await Promise.all([documentsApi.list(), api.list()]);
      setDocs(docList);
      setApplications(appList);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  // While anything is generating, refresh the list so its status changes on screen.
  useEffect(() => {
    if (!hasPending) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [hasPending]);

  const updateRow = (id, changes) =>
    setRows((current) => current.map((r) => (r.id === id ? { ...r, ...changes } : r)));

  const removeRow = (id) =>
    setRows((current) => (current.length > 1 ? current.filter((r) => r.id !== id) : current));

  // Pasting several URLs into one cell fills one row per URL, each with the same resume choice.
  const handlePaste = (id, e) => {
    const text = e.clipboardData.getData('text');
    const parts = text.split(/[,\n\r]+/).map((u) => u.trim()).filter(Boolean);
    if (parts.length <= 1) return;
    e.preventDefault();
    setRows((current) => {
      const index = current.findIndex((r) => r.id === id);
      const resume = current[index].resume;
      const added = parts.slice(1).map((url) => ({ ...newRow(url), resume }));
      const updated = [...current];
      updated[index] = { ...updated[index], url: parts[0] };
      updated.splice(index + 1, 0, ...added);
      return updated;
    });
  };

  const generate = async (e) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await documentsApi.createBatch({
        items: filledRows.map((r) => ({ job_url: r.url.trim(), resume: r.resume })),
      });
      setRows([newRow()]);
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const [pendingDelete, setPendingDelete] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [describeId, setDescribeId] = useState(null);

  // Generate a document set again. With no text, the stored description or the job page is used.
  const regenerate = async (doc, jobDescription = null) => {
    setError('');
    try {
      await documentsApi.generate(doc.id, jobDescription);
      setDescribeId(null);
      await load();
    } catch (err) {
      setError(err.message);
    }
  };

  const confirmRemove = async () => {
    setDeleting(true);
    try {
      await documentsApi.remove(pendingDelete.id);
      if (openId === pendingDelete.id) setOpenId(null);
      setPendingDelete(null);
      await load();
    } catch (err) {
      setError(err.message);
      setPendingDelete(null);
    } finally {
      setDeleting(false);
    }
  };

  return (
    <section className="documents">
      <form className="doc-form" onSubmit={generate}>
        <h2>Generate resume and cover letter</h2>
        <p className="muted">
          Add one row per job posting and choose the resume to tailor. Each row gets its own resume and
          cover letter PDFs, linked to the application with the same URL or to a new Wishlist entry.
          Status changes from IN_PROGRESS to FINISHED or FAILED as each one completes. Pasting several
          URLs into one box adds a row for each.
        </p>
        <table className="url-table">
          <thead>
            <tr>
              <th>Job URL</th>
              <th>Resume</th>
              <th aria-label="Remove" />
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>
                  <input
                    type="text"
                    placeholder="https://company.com/jobs/123"
                    aria-label="Job URL"
                    value={row.url}
                    onChange={(e) => updateRow(row.id, { url: e.target.value })}
                    onPaste={(e) => handlePaste(row.id, e)}
                    disabled={busy}
                  />
                </td>
                <td>
                  <select
                    aria-label="Resume"
                    value={row.resume}
                    onChange={(e) => updateRow(row.id, { resume: e.target.value })}
                    disabled={busy}
                  >
                    {RESUME_CHOICES.map((choice) => (
                      <option key={choice} value={choice}>
                        {choice}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => removeRow(row.id)}
                    disabled={busy || rows.length === 1}
                  >
                    Remove
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="doc-url-row">
          <button type="button" className="btn" onClick={() => setRows((r) => [...r, newRow()])} disabled={busy}>
            Add URL
          </button>
          <button type="submit" className="btn primary" disabled={busy || filledRows.length === 0}>
            {busy ? 'Starting…' : `Generate${filledRows.length > 1 ? ` (${filledRows.length})` : ''}`}
          </button>
        </div>
      </form>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <h2 className="section-title">Generated documents</h2>
      {loading ? (
        <p className="muted">Loading…</p>
      ) : docs.length === 0 ? (
        <p className="empty">Nothing generated yet.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Role</th>
                <th>Application</th>
                <th>Resume</th>
                <th>Model</th>
                <th>Created</th>
                <th>Status</th>
                <th>Job description</th>
                <th>Documents</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {docs.map((doc) => {
                const finished = doc.status === 'FINISHED';
                const generating = doc.status === 'IN_PROGRESS';
                return (
                  <Fragment key={doc.id}>
                  <tr>
                    <td className="strong">{doc.company}</td>
                    <td>
                      {doc.job_title}
                      <div>
                        <a href={doc.job_url} target="_blank" rel="noreferrer" className="small">
                          Job posting
                        </a>
                      </div>
                    </td>
                    <td>
                      <span>{linkedLabel(doc, applications)}</span>
                    </td>
                    <td className="small">{doc.resume_template}</td>
                    <td className="small">{doc.llm_provider ?? '—'}</td>
                    <td>{doc.created_at.replace('T', ' ')}</td>
                    <td>
                      <StatusBadge status={doc.status} />
                      {doc.status === 'FAILED' && doc.error && <div className="small error-text">{doc.error}</div>}
                    </td>
                    <td className="small">
                    <div className="desc-cell">
                      <span className={doc.job_description ? 'desc-state has-text' : 'desc-state'}>
                        {doc.job_description ? `${doc.job_description.length} characters` : 'None'}
                      </span>
                      <button
                        type="button"
                        className="btn"
                        onClick={() => setDescribeId(describeId === doc.id ? null : doc.id)}
                        disabled={generating}
                      >
                        {doc.job_description ? 'Edit' : 'Add'}
                      </button>
                      <button type="button" className="btn" onClick={() => regenerate(doc)} disabled={generating}>
                        Generate again
                      </button>
                    </div>
                  </td>
                    <td className="actions">
                      {finished ? (
                        <>
                          <button
                            type="button"
                            className="btn"
                            onClick={() => setOpenId(openId === doc.id ? null : doc.id)}
                          >
                            Details
                          </button>
                          <a className="btn" href={documentsApi.downloadUrl(doc.id, 'resume.pdf')}>
                            Resume PDF
                          </a>
                          <a className="btn" href={documentsApi.downloadUrl(doc.id, 'cover-letter.pdf')}>
                            Cover letter PDF
                          </a>
                        </>
                      ) : (
                        <span className="muted small">{doc.status === 'IN_PROGRESS' ? 'Generating…' : '—'}</span>
                      )}
                    </td>
                    <td>
                      <button type="button" className="btn danger" onClick={() => setPendingDelete(doc)}>
                        Delete
                      </button>
                    </td>
                  </tr>
                  {describeId === doc.id && (
                    <tr className="desc-row">
                      <td colSpan={10}>
                        <DescriptionEditor
                          doc={doc}
                          onSave={(text) => regenerate(doc, text)}
                          onClose={() => setDescribeId(null)}
                        />
                      </td>
                    </tr>
                  )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {openId && <DocumentDetails key={openId} docId={openId} onClose={() => setOpenId(null)} />}
      {pendingDelete && (
        <ConfirmDialog
          title="Delete these documents?"
          busy={deleting}
          onConfirm={confirmRemove}
          onCancel={() => setPendingDelete(null)}
        >
          <p>
            <strong>{pendingDelete.company}</strong> — {pendingDelete.job_title}
          </p>
          <p>
            The resume PDF and cover letter PDF for this job are permanently deleted. This can&apos;t be undone.
            The application, if any, is kept.
          </p>
        </ConfirmDialog>
      )}
    </section>
  );
}

function DescriptionEditor({ doc, onSave, onClose }) {
  const [text, setText] = useState(doc.job_description ?? '');
  const trimmed = text.trim();
  return (
    <div className="desc-editor">
      <p className="muted small">
        Paste the full job posting. This text is used in place of the job page for this document set, and it
        is kept for later generations.
      </p>
      <textarea
        rows={8}
        value={text}
        placeholder="Paste the job description here"
        onChange={(e) => setText(e.target.value)}
        autoFocus
      />
      <div className="doc-url-row">
        <span className="muted small">{trimmed.length} characters</span>
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
        <button type="button" className="btn primary" disabled={!trimmed} onClick={() => onSave(trimmed)}>
          Save and generate
        </button>
      </div>
    </div>
  );
}
