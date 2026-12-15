export default function Legend({ year }) {
  return (
    <section className="legend float" aria-labelledby="legend-title">
      <h3 id="legend-title">Heiße Tage · {year}</h3>
      <p>Einheit: Tage pro Jahr</p>
      <div
        className="legend-bar"
        role="img"
        aria-label="Farbskala von 0 bis 50 heiße Tage pro Jahr"
      />
      <div className="legend-scale">
        <span>0</span>
        <span>25</span>
        <span>50</span>
      </div>
      <p className="muted">Daten: Deutscher Wetterdienst (DWD)</p>
    </section>
  );
}
