import { STATUSES } from '../api.js';

export default function StatsBar({ stats, activeStatus, onSelect }) {
  const tiles = [{ label: 'Total', value: stats.total, status: '' }].concat(
    STATUSES.map((s) => ({ label: s, value: stats.by_status[s] ?? 0, status: s })),
  );

  return (
    <section className="stats" aria-label="Application counts by status">
      {tiles.map((tile) => (
        <button
          key={tile.label}
          type="button"
          className={`stat${activeStatus === tile.status ? ' active' : ''}`}
          onClick={() => onSelect(tile.status)}
        >
          <span className="stat-count">{tile.value}</span>
          <span className="stat-label">{tile.label}</span>
        </button>
      ))}
    </section>
  );
}
