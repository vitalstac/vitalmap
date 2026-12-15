export default function Legend({ year, hotDaysVisible, agentLayers }) {
  return (
    <section className="legend float" aria-label="Legende">
      {hotDaysVisible && (
        <div className="legend-entry">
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
        </div>
      )}
      {agentLayers
        .filter((layer) => layer.visible)
        .map((layer) => (
          <div className="legend-entry" key={layer.layer_id}>
            <h3>{layer.legend.title || layer.title}</h3>
            <p>Einheit: {layer.legend.unit || 'nicht angegeben'}</p>
            {layer.legend.classes?.length > 0 ? (
              <ul className="legend-classes">
                {layer.legend.classes.map((item) => (
                  <li key={`${item.value}-${item.name}`}>
                    <span
                      className="legend-swatch"
                      style={{ backgroundColor: item.color_hint }}
                      aria-hidden="true"
                    />
                    {item.name}
                  </li>
                ))}
              </ul>
            ) : (
              <>
                <div className="legend-bar" />
                <div className="legend-scale">
                  <span>{layer.legend.rescale?.[0] ?? 'min'}</span>
                  <span>{layer.legend.rescale?.[1] ?? 'max'}</span>
                </div>
              </>
            )}
            {layer.legend.source && (
              <p className="muted">Daten: {layer.legend.source}</p>
            )}
          </div>
        ))}
    </section>
  );
}
