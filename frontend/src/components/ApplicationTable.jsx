import { STATUSES, documentsApi } from '../api.js';

const LOCKED_HINT =
  'Locked: this application has generated documents. Its details can no longer be edited; the status can still change.';

// Opens the posting, downloads the generated PDFs to the browser, and marks a Wishlist entry as Applied.
// The application form itself is left for the user to fill and submit.
function startApplication(app, doc, onStatusChange) {
  if (app.job_url) {
    window.open(app.job_url, '_blank', 'noopener');
  }
  for (const kind of ['resume.pdf', 'cover-letter.pdf']) {
    const link = document.createElement('a');
    link.href = documentsApi.downloadUrl(doc.id, kind);
    link.download = kind;
    document.body.appendChild(link);
    link.click();
    link.remove();
  }
  if (app.status === 'Wishlist') {
    onStatusChange(app, 'Applied');
  }
}

export default function ApplicationTable({ items, docsByApp = {}, onEdit, onDelete, onStatusChange }) {
  if (items.length === 0) {
    return <p className="empty">No applications match. Add one to get started.</p>;
  }

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Company</th>
            <th>Role</th>
            <th>Location</th>
            <th>Status</th>
            <th>Applied</th>
            <th>Job link</th>
            <th>Documents</th>
            <th aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {items.map((app) => (
            <tr key={app.id}>
              <td className="strong">{app.company}</td>
              <td>{app.role_title}</td>
              <td>{app.location || '—'}</td>
              <td>
                <select
                  className={`badge badge-${app.status.toLowerCase()}`}
                  value={app.status}
                  aria-label={`Status for ${app.company}`}
                  onChange={(e) => onStatusChange(app, e.target.value)}
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </td>
              <td>{app.applied_on || '—'}</td>
              <td>
                {app.job_url ? (
                  <a href={app.job_url} target="_blank" rel="noreferrer">
                    Open
                  </a>
                ) : (
                  '—'
                )}
              </td>
              <td>
                {docsByApp[app.id] ? (
                  <span className="doc-links">
                    <a href={documentsApi.downloadUrl(docsByApp[app.id].id, 'resume.pdf')}>Resume</a>
                    {' · '}
                    <a href={documentsApi.downloadUrl(docsByApp[app.id].id, 'cover-letter.pdf')}>Cover letter</a>
                  </span>
                ) : (
                  '—'
                )}
              </td>
              <td className="actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => startApplication(app, docsByApp[app.id], onStatusChange)}
                  disabled={!docsByApp[app.id]}
                  title={docsByApp[app.id] ? 'Open the posting, download the documents, mark as Applied' : 'Generate documents first'}
                >
                  Apply
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => onEdit(app)}
                  disabled={Boolean(docsByApp[app.id])}
                  title={docsByApp[app.id] ? LOCKED_HINT : 'Edit this application'}
                >
                  Edit
                </button>
                <button type="button" className="btn danger" onClick={() => onDelete(app)}>
                  Delete
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
