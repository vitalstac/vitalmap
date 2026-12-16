// Classic (non-AI) catalog search: GET {STAC}/collections with q, bbox,
// datetime and a CQL2-JSON filter on the health:* collection fields.

export const STAC_URL = (
  import.meta.env?.VITE_STAC_URL || 'http://localhost:8080/stac'
).replace(/\/$/, '');

const PAGE_SIZE = 10;

export const STATUS_LABELS = {
  completed: 'abgeschlossen',
  onGoing: 'laufend',
  planned: 'geplant',
  underDevelopment: 'in Entwicklung',
  historicalArchive: 'historisches Archiv',
  obsolete: 'veraltet',
};

export const UPDATE_LABELS = {
  continual: 'kontinuierlich',
  daily: 'täglich',
  weekly: 'wöchentlich',
  fortnightly: 'zweiwöchentlich',
  monthly: 'monatlich',
  quarterly: 'vierteljährlich',
  biannually: 'halbjährlich',
  annually: 'jährlich',
  asNeeded: 'bei Bedarf',
  irregular: 'unregelmäßig',
  notPlanned: 'nicht geplant',
  unknown: 'unbekannt',
};

export const TYPE_LABELS = {
  grid: 'Raster',
  vector: 'Vektor',
  timeSeries: 'Zeitreihe',
  textTable: 'Tabelle',
  tin: 'TIN',
  stereoModel: 'Stereomodell',
  video: 'Video',
};

const LICENSE_LABELS = {
  other: 'Andere',
};

const THEME_LABELS = {
  Health: 'Gesundheit',
  'Human health and safety': 'Gesundheit und Sicherheit',
};

function formatLicense(code) {
  if (!code) return null;
  return LICENSE_LABELS[code] ?? code;
}

function formatThemeLabel(value) {
  if (!value) return null;
  return THEME_LABELS[value] ?? value;
}

export const STATUS_FACETS = ['completed', 'onGoing'];
export const TYPE_FACETS = ['grid', 'vector', 'timeSeries'];
export const UPDATE_FACETS = ['annually', 'weekly', 'daily'];
export const FORMAT_FACETS = ['COG', 'FlatGeobuf', 'GeoJSON', 'CSV'];

const TEMPORAL_RESOLUTION_LABELS = {
  P1Y: 'jährlich',
  P1M: 'monatlich',
  P1W: 'wöchentlich',
  P1D: 'täglich',
  PT1H: 'stündlich',
};

const LINK_LABELS = {
  via: 'Quelle',
  license: 'Lizenz',
  describedby: 'Beschreibung',
  'cite-as': 'Zitierhinweis',
  about: 'Weitere Informationen',
};

export const INITIAL_FORM = {
  q: '',
  from: '',
  to: '',
  space: 'view',
  status: Object.fromEntries(STATUS_FACETS.map((key) => [key, false])),
  type: Object.fromEntries(TYPE_FACETS.map((key) => [key, false])),
  update: 'all',
  format: 'all',
};

function selected(group) {
  return Object.keys(group).filter((key) => group[key]);
}

function contains(property, value) {
  return { op: 'a_contains', args: [{ property }, [value]] };
}

export function buildFilter(form) {
  const clauses = [];

  const statuses = selected(form.status);
  if (statuses.length) {
    clauses.push({
      op: 'in',
      args: [{ property: 'health:status' }, statuses],
    });
  }

  const types = selected(form.type).map((type) =>
    contains('health:representation_type', type),
  );
  if (types.length === 1) clauses.push(types[0]);
  else if (types.length > 1) clauses.push({ op: 'or', args: types });

  if (form.update !== 'all') {
    clauses.push({
      op: '=',
      args: [{ property: 'health:update_frequency' }, form.update],
    });
  }
  if (form.format !== 'all') {
    clauses.push(contains('health:format', form.format));
  }

  if (clauses.length === 0) return null;
  return clauses.length === 1 ? clauses[0] : { op: 'and', args: clauses };
}

function clamp(value, limit) {
  return Math.min(limit, Math.max(-limit, value));
}

function formatBbox(bbox) {
  const [west, south, east, north] = bbox;
  return [
    clamp(west, 180),
    clamp(south, 90),
    clamp(east, 180),
    clamp(north, 90),
  ]
    .map((value) => Number(value.toFixed(4)))
    .join(',');
}

export function buildDatetime(from, to) {
  if (!from && !to) return null;
  if (from && to && from > to) {
    throw new Error('Das Startdatum liegt nach dem Enddatum.');
  }
  return `${from ? `${from}T00:00:00Z` : '..'}/${to ? `${to}T23:59:59Z` : '..'}`;
}

export function buildSearchParams(form, bbox) {
  const params = new URLSearchParams({ limit: String(PAGE_SIZE) });

  const q = form.q.trim();
  if (q) params.set('q', q);

  if (
    form.space === 'view' &&
    Array.isArray(bbox) &&
    bbox.length === 4 &&
    bbox.every(Number.isFinite)
  ) {
    params.set('bbox', formatBbox(bbox));
  }

  const datetime = buildDatetime(form.from, form.to);
  if (datetime) params.set('datetime', datetime);

  const filter = buildFilter(form);
  if (filter) {
    params.set('filter', JSON.stringify(filter));
    params.set('filter-lang', 'cql2-json');
  }
  return params;
}

export function extractPaging(links, baseUrl) {
  const paging = { next: null, prev: null };
  if (!Array.isArray(links)) return paging;

  for (const link of links) {
    if (!link || typeof link.href !== 'string') continue;
    if (link.rel === 'next') {
      paging.next = new URL(link.href, baseUrl).toString();
    }
    if (link.rel === 'prev' || link.rel === 'previous') {
      paging.prev = new URL(link.href, baseUrl).toString();
    }
  }

  return paging;
}

export function formatRequest(url) {
  const parsed = new URL(url);
  const query = parsed.search
    ? decodeURIComponent(parsed.search.slice(1).replace(/\+/g, '%20'))
    : '';
  return `GET ${parsed.pathname}${query ? `?${query}` : ''}`;
}

export async function fetchCollections(url, { signal } = {}) {
  let response;
  try {
    response = await fetch(url, { signal });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error(
      'Der Katalog ist nicht erreichbar. Prüfe, ob die STAC API auf Port 8080 läuft.',
      { cause: error },
    );
  }
  if (!response.ok) {
    throw new Error(`Der Katalog antwortet mit HTTP ${response.status}.`);
  }

  const body = await response.json();
  return {
    collections: Array.isArray(body.collections) ? body.collections : [],
    request: formatRequest(url),
    url,
    paging: extractPaging(body.links, url),
  };
}

export async function searchCollections(form, bbox, { signal } = {}) {
  const params = buildSearchParams(form, bbox);
  const url = `${STAC_URL}/collections?${params}`;
  return fetchCollections(url, { signal });
}

function year(iso) {
  return iso ? iso.slice(0, 4) : null;
}

function day(iso) {
  return iso ? iso.slice(0, 10) : null;
}

function interval(collection) {
  return collection.extent?.temporal?.interval?.[0] ?? [];
}

export function formatPeriod(collection) {
  const [start, end] = interval(collection);
  if (!start && !end) return null;
  if (!end) return `ab ${year(start)}`;
  if (!start) return `bis ${year(end)}`;
  return year(start) === year(end)
    ? year(start)
    : `${year(start)}–${year(end)}`;
}

function formatFullPeriod(collection) {
  const [start, end] = interval(collection);
  if (!start && !end) return null;
  if (!end) return `ab ${day(start)} (laufend)`;
  if (!start) return `bis ${day(end)}`;
  return `${day(start)} – ${day(end)}`;
}

function formatSpatialResolution(meters) {
  if (!Number.isFinite(meters)) return null;
  return meters >= 1000 ? `${meters / 1000} km (${meters} m)` : `${meters} m`;
}

function formatBboxLabel(collection) {
  const bbox = collection.extent?.spatial?.bbox?.[0];
  if (!Array.isArray(bbox) || bbox.length < 4) return null;
  const [west, south, east, north] = bbox.map((value) =>
    Number(value).toFixed(2),
  );
  return `West ${west}, Süd ${south}, Ost ${east}, Nord ${north}`;
}

function label(labels, code) {
  return labels[code] ?? code;
}

function list(value) {
  return Array.isArray(value) ? value : value ? [value] : [];
}

function isHttp(href) {
  return typeof href === 'string' && /^https?:\/\//.test(href);
}

export function collectionSummary(collection) {
  const status = collection['health:status'];
  const update = collection['health:update_frequency'];
  return {
    id: collection.id,
    title: collection.title || collection.id,
    provider: collection.providers?.[0]?.name ?? null,
    period: formatPeriod(collection),
    badges: [
      ...list(collection['health:representation_type']).map((type) =>
        label(TYPE_LABELS, type),
      ),
      ...(status ? [label(STATUS_LABELS, status)] : []),
      ...(update ? [label(UPDATE_LABELS, update)] : []),
    ],
  };
}

export function collectionDetails(collection) {
  const rows = [];
  const add = (name, value) => {
    if (value !== null && value !== undefined && value !== '') {
      rows.push([name, value]);
    }
  };

  const types = list(collection['health:representation_type']);
  const status = collection['health:status'];
  const update = collection['health:update_frequency'];
  const resolution = collection['health:temporal_resolution'];
  const scale = collection['health:scale'];
  const units = [
    ...new Set(
      Object.values(collection.assets ?? {})
        .map((asset) => asset.unit)
        .filter(Boolean),
    ),
  ];

  add(
    'Repräsentationstyp',
    types.length ? types.map((t) => label(TYPE_LABELS, t)).join(', ') : null,
  );
  add('Zeitraum', formatFullPeriod(collection));
  add('Räumliche Ausdehnung', formatBboxLabel(collection));
  add(
    'Räumliche Auflösung',
    formatSpatialResolution(collection['health:spatial_resolution']),
  );
  add(
    'Maßstab',
    Number.isFinite(scale) ? `1 : ${scale.toLocaleString('de-DE')}` : null,
  );
  add(
    'Zeitliche Auflösung',
    resolution
      ? TEMPORAL_RESOLUTION_LABELS[resolution]
        ? `${TEMPORAL_RESOLUTION_LABELS[resolution]} (${resolution})`
        : resolution
      : null,
  );
  add('Einheit', units.join(', '));
  add('Status', status ? `${label(STATUS_LABELS, status)} (${status})` : null);
  add(
    'Aktualisierung',
    update ? `${label(UPDATE_LABELS, update)} (${update})` : null,
  );
  add('Format', list(collection['health:format']).join(', '));
  add('Lizenz', formatLicense(collection.license));

  const seen = new Set();
  const links = (collection.links ?? [])
    .filter((link) => LINK_LABELS[link.rel] && isHttp(link.href))
    .filter((link) => !seen.has(link.href) && seen.add(link.href))
    .map((link) => ({
      label: link.title || LINK_LABELS[link.rel],
      href: link.href,
    }));

  const assets = Object.entries(collection.assets ?? {}).map(
    ([key, asset]) => ({
      key,
      title: asset.title || key,
      href: isHttp(asset.href) ? asset.href : null,
    }),
  );

  return {
    id: collection.id,
    title: collection.title || collection.id,
    description: collection.description || null,
    keywords: collection.keywords ?? [],
    themes: (collection.themes ?? [])
      .flatMap((theme) =>
        (theme.concepts ?? []).map((concept) => concept.title || concept.id),
      )
      .map((label) => formatThemeLabel(label))
      .filter(Boolean),
    rows,
    providers: (collection.providers ?? []).map((provider) => ({
      name: provider.name,
      roles: provider.roles ?? [],
      href: isHttp(provider.url) ? provider.url : null,
    })),
    links,
    assets,
    rawHref: `${STAC_URL}/collections/${encodeURIComponent(collection.id)}`,
    request: `GET ${new URL(STAC_URL).pathname.replace(/\/$/, '')}/collections/${collection.id}`,
  };
}
