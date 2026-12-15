const MIN_YEAR = 1951;
const MAX_YEAR = 2025;
const UNAVAILABLE_DATASETS = [
  { id: 'eea-pm25-annual-mean', title: 'Feinstaub (PM2.5, EEA)' },
  { id: 'worldpop-deu-population', title: 'Bevölkerung (WorldPop)' },
  { id: 'rki-covid19-incidence-districts', title: 'COVID-19-Inzidenz (RKI)' },
  { id: 'inkar-gp-density-districts', title: 'Hausärztedichte (INKAR)' },
  { id: 'osm-hospitals-nrw', title: 'Krankenhäuser (OSM, NRW)' },
];

export default function LayerPanel({
  year,
  onYearChange,
  hotDaysVisible,
  onHotDaysChange,
  opacity,
  onOpacityChange,
  agentLayers,
  onAgentLayerToggle,
  onAgentLayerRemove,
}) {
  return (
    <details className="layers float" aria-labelledby="layers-title">
      <summary className="layers-summary" id="layers-title">
        Ebenen
      </summary>
      <div className="layers-content">
        <label className="inline">
          <input
            type="checkbox"
            checked={hotDaysVisible}
            onChange={(event) => onHotDaysChange(event.target.checked)}
          />
          Heiße Tage (DWD)
        </label>

        {UNAVAILABLE_DATASETS.filter(
          (dataset) =>
            !agentLayers.some((layer) => layer.collection_id === dataset.id),
        ).map((dataset) => (
          <div className="layer-unavailable" key={dataset.id}>
            <label className="inline">
              <input
                type="checkbox"
                disabled
                aria-label={`${dataset.title} hat keine Items`}
              />
              <span>{dataset.title}</span>
            </label>
            <small>0 Items</small>
          </div>
        ))}

        {agentLayers.map((layer) => (
          <div className="agent-layer" key={layer.layer_id}>
            <label className="inline">
              <input
                type="checkbox"
                checked={layer.visible}
                onChange={(event) =>
                  onAgentLayerToggle(layer.layer_id, event.target.checked)
                }
              />
              <span>{layer.title}</span>
            </label>
            <button
              type="button"
              className="layer-remove"
              aria-label={`${layer.title} entfernen`}
              onClick={() => onAgentLayerRemove(layer.layer_id)}
            >
              ×
            </button>
          </div>
        ))}

        {hotDaysVisible && (
          <>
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
          </>
        )}
      </div>
    </details>
  );
}
