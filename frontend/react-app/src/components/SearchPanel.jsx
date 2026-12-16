import StacRequest from './StacRequest.jsx';
import {
  FORMAT_FACETS,
  STATUS_LABELS,
  TYPE_LABELS,
  UPDATE_FACETS,
  UPDATE_LABELS,
} from '../lib/stacSearch.js';

export default function SearchPanel({
  form,
  onFormChange,
  onReset,
  onSearch,
  search,
}) {
  const toggle = (group, key) =>
    onFormChange({ [group]: { ...form[group], [key]: !form[group][key] } });
  const loading = search.status === 'loading';

  return (
    <section className="panel" aria-labelledby="search-title">
      <h2 id="search-title" className="panel-title">
        Klassische Suche (ohne KI)
      </h2>

      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSearch();
        }}
      >
        <label className="field">
          Freitext
          <input
            type="search"
            value={form.q}
            onChange={(e) => onFormChange({ q: e.target.value })}
          />
        </label>

        <div className="field">
          Zeitraum
          <div className="range">
            <input
              type="date"
              aria-label="Von"
              value={form.from}
              onChange={(e) => onFormChange({ from: e.target.value })}
            />
            <span aria-hidden="true">–</span>
            <input
              type="date"
              aria-label="Bis"
              value={form.to}
              onChange={(e) => onFormChange({ to: e.target.value })}
            />
          </div>
        </div>

        <fieldset className="field">
          <legend>Raum</legend>
          <label className="inline">
            <input
              type="radio"
              name="space"
              checked={form.space === 'view'}
              onChange={() => onFormChange({ space: 'view' })}
            />
            aktueller Kartenausschnitt
          </label>
          <label className="inline">
            <input
              type="radio"
              name="space"
              checked={form.space === 'all'}
              onChange={() => onFormChange({ space: 'all' })}
            />
            ohne räumliche Einschränkung
          </label>
          <label className="inline muted">
            <input type="radio" name="space" disabled />
            Rechteck auf der Karte zeichnen (noch nicht verfügbar)
          </label>
        </fieldset>

        <fieldset className="facets">
          <legend>
            Facetten <span className="muted">(Bonus, Health-Felder)</span>
          </legend>
          <div className="facet-row">
            Status:
            {Object.keys(form.status).map((key) => (
              <label key={key} className="inline">
                <input
                  type="checkbox"
                  checked={form.status[key]}
                  onChange={() => toggle('status', key)}
                />{' '}
                {STATUS_LABELS[key]}
              </label>
            ))}
          </div>
          <div className="facet-row">
            Repräsentation:
            {Object.keys(form.type).map((key) => (
              <label key={key} className="inline">
                <input
                  type="checkbox"
                  checked={form.type[key]}
                  onChange={() => toggle('type', key)}
                />{' '}
                {TYPE_LABELS[key]}
              </label>
            ))}
          </div>
          <div className="facet-row">
            <label className="inline">
              Aktualisierung:
              <select
                value={form.update}
                onChange={(e) => onFormChange({ update: e.target.value })}
              >
                <option value="all">alle</option>
                {UPDATE_FACETS.map((key) => (
                  <option key={key} value={key}>
                    {UPDATE_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <label className="inline">
              Format:
              <select
                value={form.format}
                onChange={(e) => onFormChange({ format: e.target.value })}
              >
                <option value="all">alle</option>
                {FORMAT_FACETS.map((key) => (
                  <option key={key} value={key}>
                    {key}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </fieldset>

        <div className="search-actions">
          <button type="submit" className="btn" disabled={loading}>
            {loading ? 'Suche läuft …' : 'Suchen'}
          </button>
          <button type="button" className="plain muted" onClick={onReset}>
            Filter zurücksetzen
          </button>
        </div>
      </form>

      {search.status === 'error' && (
        <p className="search-error" role="alert">
          {search.error}
        </p>
      )}
      {search.request && (
        <StacRequest
          label="Ausgeführte Anfrage"
          request={search.request}
          rawHref={search.url}
          defaultOpen
        />
      )}
    </section>
  );
}
