import StacRequest from './StacRequest.jsx';
import { collectionDetails, collectionSummary } from '../lib/stacSearch.js';

function Message({ role, children }) {
  return (
    <p className="results-message muted" role={role}>
      {children}
    </p>
  );
}

function Section({ title, children }) {
  return (
    <section className="detail-section">
      <h4>{title}</h4>
      {children}
    </section>
  );
}

function CollectionDetail({ collection, onBack }) {
  const detail = collectionDetails(collection);

  return (
    <article className="detail" aria-label={detail.title}>
      <button type="button" className="plain detail-back" onClick={onBack}>
        ‹ Zurück zur Liste
      </button>
      <h3>{detail.title}</h3>

      {detail.description && <p>{detail.description}</p>}

      {detail.rows.length > 0 && (
        <Section title="Eckdaten">
          <dl className="keydata">
            {detail.rows.map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </Section>
      )}

      {detail.themes.length > 0 && (
        <Section title="Themen">
          <ul className="badges">
            {detail.themes.map((theme) => (
              <li key={theme} className="badge">
                {theme}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {detail.keywords.length > 0 && (
        <Section title="Schlagwörter">
          <ul className="badges">
            {detail.keywords.map((keyword) => (
              <li key={keyword} className="badge">
                {keyword}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {detail.providers.length > 0 && (
        <Section title="Anbieter">
          <ul className="detail-list">
            {detail.providers.map((provider) => (
              <li key={provider.name}>
                {provider.href ? (
                  <a href={provider.href} target="_blank" rel="noreferrer">
                    {provider.name}
                  </a>
                ) : (
                  provider.name
                )}
                {provider.roles.length > 0 && (
                  <span className="muted"> ({provider.roles.join(', ')})</span>
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      {detail.links.length > 0 && (
        <Section title="Verweise">
          <ul className="detail-list">
            {detail.links.map((link) => (
              <li key={link.href}>
                <a href={link.href} target="_blank" rel="noreferrer">
                  {link.label} ↗
                </a>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {detail.assets.length > 0 && (
        <Section title="Daten">
          <ul className="detail-list">
            {detail.assets.map((asset) => (
              <li key={asset.key}>
                {asset.href ? (
                  <a href={asset.href} target="_blank" rel="noreferrer">
                    {asset.title} ↗
                  </a>
                ) : (
                  asset.title
                )}
              </li>
            ))}
          </ul>
        </Section>
      )}

      <StacRequest
        label="STAC-Collection"
        request={detail.request}
        rawHref={detail.rawHref}
        defaultOpen={false}
      />
    </article>
  );
}

function ResultList({ collections, paging, loading, onSelect, onPage }) {
  return (
    <>
      <p className="muted" role="status">
        {collections.length === 1
          ? '1 Datensatz gefunden'
          : `${collections.length} Datensätze gefunden`}
      </p>
      <ul className="result-list">
        {collections.map((collection) => {
          const summary = collectionSummary(collection);
          return (
            <li key={summary.id} className="result-card">
              <div className="result-body">
                <h3>
                  <button
                    type="button"
                    className="plain result-title"
                    onClick={() => onSelect(summary.id)}
                  >
                    {summary.title}
                  </button>
                </h3>
                {(summary.provider || summary.period) && (
                  <p className="muted">
                    {[summary.provider, summary.period]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                )}
                {summary.badges.length > 0 && (
                  <ul className="badges">
                    {summary.badges.map((badge) => (
                      <li key={badge} className="badge">
                        {badge}
                      </li>
                    ))}
                  </ul>
                )}
                <div className="result-actions">
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => onSelect(summary.id)}
                  >
                    Metadaten
                  </button>
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      {(paging?.prev || paging?.next) && (
        <div className="results-pager">
          <button
            type="button"
            className="btn small"
            disabled={!paging?.prev || loading}
            onClick={() => onPage(paging.prev)}
          >
            Vorherige
          </button>
          <button
            type="button"
            className="btn small"
            disabled={!paging?.next || loading}
            onClick={() => onPage(paging.next)}
          >
            Nächste
          </button>
        </div>
      )}
    </>
  );
}

export default function ResultsPanel({
  open,
  onToggle,
  search,
  selectedId,
  onSelect,
  onPage,
}) {
  const selected = search.collections.find((c) => c.id === selectedId);
  const loading = search.status === 'loading';

  return (
    <aside className="results" data-collapsed={!open} aria-label="Ergebnisse">
      <div className="results-head">
        <h2 className="panel-title results-title">Ergebnisse</h2>
        <button
          className="plain collapse"
          aria-expanded={open}
          aria-label={open ? 'Ergebnisse einklappen' : 'Ergebnisse ausklappen'}
          onClick={onToggle}
        >
          {open ? '›' : '‹'}
        </button>
      </div>
      {open && (
        <div className="results-body">
          {search.status === 'idle' && (
            <Message>
              Starte links eine Suche, um passende Datensätze zu sehen.
            </Message>
          )}
          {search.status === 'loading' && (
            <Message role="status">Suche läuft …</Message>
          )}
          {search.status === 'error' && (
            <Message role="alert">{search.error}</Message>
          )}
          {search.status === 'done' && search.collections.length === 0 && (
            <Message role="status">
              Keine Datensätze gefunden. Passe die Filter an oder erweitere den
              Kartenausschnitt.
            </Message>
          )}
          {search.status === 'done' &&
            search.collections.length > 0 &&
            (selected ? (
              <CollectionDetail
                collection={selected}
                onBack={() => onSelect(null)}
              />
            ) : (
              <ResultList
                collections={search.collections}
                paging={search.paging}
                loading={loading}
                onSelect={onSelect}
                onPage={onPage}
              />
            ))}
        </div>
      )}
    </aside>
  );
}
