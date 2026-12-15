const MIN_YEAR = 1951;
const MAX_YEAR = 2025;

export default function LayerPanel({
  year,
  onYearChange,
  hotDaysVisible,
  onHotDaysChange,
  opacity,
  onOpacityChange,
}) {
  return (
    <section className="layers float" aria-labelledby="layers-title">
      <h3 id="layers-title">Ebenen</h3>

      <label className="inline">
        <input
          type="checkbox"
          checked={hotDaysVisible}
          onChange={(event) => onHotDaysChange(event.target.checked)}
        />
        Heiße Tage (DWD)
      </label>

      <label className="opacity">
        Deckkraft
        <input
          type="range"
          min="0"
          max="100"
          value={Math.round(opacity * 100)}
          onChange={(event) =>
            onOpacityChange(Number(event.target.value) / 100)
          }
          aria-label="Deckkraft der Datenebene"
        />
      </label>

      <div className="year" role="group" aria-label="Jahr">
        Jahr:
        <button
          aria-label="Vorheriges Jahr"
          disabled={year <= MIN_YEAR}
          onClick={() => onYearChange(year - 1)}
        >
          ‹
        </button>
        <strong>{year}</strong>
        <button
          aria-label="Nächstes Jahr"
          disabled={year >= MAX_YEAR}
          onClick={() => onYearChange(year + 1)}
        >
          ›
        </button>
      </div>
    </section>
  );
}
