/** Ряд крупных показателей внутри карточки отчёта. */
export function StatRow({ stats }: { stats: [string, string][] }) {
  return (
    <div className="response-stats">
      {stats.map(([value, label]) => (
        <div key={label}>
          <strong>{value}</strong>
          <span>{label}</span>
        </div>
      ))}
    </div>
  );
}
