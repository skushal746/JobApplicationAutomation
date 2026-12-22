import { useEffect, useState } from 'react';
import { documentsApi } from '../api.js';

function KeywordTable({ headers, rows }) {
  return (
    <div className="table-wrap details-table">
      <table>
        <thead>
          <tr>
            {headers.map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, value]) => (
            <tr key={label}>
              <td className="strong">{label}</td>
              <td className="wrap">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function DocumentDetails({ docId, onClose }) {
  const [details, setDetails] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    documentsApi.details(docId).then(setDetails).catch((err) => setError(err.message));
  }, [docId]);

  if (error) {
    return (
      <div className="alert" role="alert">
        {error}
      </div>
    );
  }
  if (!details) return <p className="muted">Loading details…</p>;

  const report = details.skill_report;
  const proposed = details.llm_output?.skill_additions ?? {};

  return (
    <section className="doc-form details">
      <div className="details-head">
        <h2>
          {details.company} — {details.job_title}
        </h2>
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="muted small">
        Generated {details.created_at.replace('T', ' ')} from{' '}
        <a href={details.job_url} target="_blank" rel="noreferrer">
          the job posting
        </a>
        .
      </p>

      <h3>Model</h3>
      {details.llm_meta?.provider ? (
        <>
          <p>
            Written by <strong>{details.llm_meta.provider}</strong> ({details.llm_meta.model}).
          </p>
          {details.llm_meta.attempts?.length > 0 && (
            <>
              <p className="muted small">Failed attempts before this answer:</p>
              <ul className="attempts">
                {details.llm_meta.attempts.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </>
          )}
        </>
      ) : (
        <p className="muted">Not recorded for this document set.</p>
      )}

      <h3>Keywords from the job description</h3>
      <div className="keywords">
        {details.keywords.map((k) => (
          <span key={k} className="chip">
            {k}
          </span>
        ))}
      </div>

      {!report ? (
        <p className="muted">
          How these keywords were added was not recorded, because this document set was generated before
          the feature existed.
        </p>
      ) : (
        <>
          <h3>Added to the resume</h3>
          {Object.keys(report.placed).length === 0 && report.additional.length === 0 ? (
            <p className="muted">Nothing new was added.</p>
          ) : (
            <KeywordTable
              headers={['Skills line', 'Keywords added']}
              rows={[
                ...Object.entries(report.placed).map(([cat, items]) => [cat, items.join(', ')]),
                ...(report.additional.length ? [['Additional Keywords', report.additional.join(', ')]] : []),
              ]}
            />
          )}

          <h3>Already in the resume (not added again)</h3>
          <p>{report.skipped.length ? report.skipped.join(', ') : 'None'}</p>

          <h3>Skills lines as they read in the PDF</h3>
          <KeywordTable
            headers={['Skills line', 'Text after editing']}
            rows={Object.entries(report.skills_after)}
          />
        </>
      )}

      <h3>What the model proposed</h3>
      {Object.keys(proposed).length === 0 ? (
        <p className="muted">None recorded.</p>
      ) : (
        <KeywordTable
          headers={['Category chosen by the model', 'Keywords']}
          rows={Object.entries(proposed).map(([cat, items]) => [cat, items.join(', ')])}
        />
      )}

      <h3>Cover letter body</h3>
      <pre className="letter-text">{details.cover_letter_text}</pre>
    </section>
  );
}
