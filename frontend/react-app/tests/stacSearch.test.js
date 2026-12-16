import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  buildDatetime,
  buildFilter,
  buildSearchParams,
  extractPaging,
  collectionDetails,
  collectionSummary,
  INITIAL_FORM,
} from '../src/lib/stacSearch.js';

const form = (patch = {}) => ({ ...INITIAL_FORM, ...patch });

test('an empty form sends no filter, datetime or text', () => {
  const params = buildSearchParams(form({ space: 'all' }), [1, 2, 3, 4]);
  assert.deepEqual([...params.keys()], ['limit']);
  assert.equal(params.get('limit'), '10');
});

test('the map view becomes a clamped bbox parameter', () => {
  const params = buildSearchParams(form(), [-200, 40, 10.123456, 95]);
  assert.equal(params.get('bbox'), '-180,40,10.1235,90');
});

test('extractPaging resolves next/prev links', () => {
  const baseUrl = 'http://localhost:8080/stac/collections?limit=10';
  const paging = extractPaging(
    [
      { rel: 'next', href: '/stac/collections?limit=10&token=abc' },
      { rel: 'prev', href: 'collections?limit=10&token=def' },
    ],
    baseUrl,
  );
  assert.equal(
    paging.next,
    'http://localhost:8080/stac/collections?limit=10&token=abc',
  );
  assert.equal(
    paging.prev,
    'http://localhost:8080/stac/collections?limit=10&token=def',
  );
});


test('facets combine into one CQL2 filter', () => {
  const filter = buildFilter(
    form({
      status: { completed: true, onGoing: true },
      type: { grid: true, vector: true, timeSeries: false },
      update: 'annually',
      format: 'COG',
    }),
  );
  assert.equal(filter.op, 'and');
  assert.deepEqual(filter.args[0], {
    op: 'in',
    args: [{ property: 'health:status' }, ['completed', 'onGoing']],
  });
  assert.equal(filter.args[1].op, 'or');
  assert.equal(filter.args[1].args.length, 2);
  assert.deepEqual(filter.args[3], {
    op: 'a_contains',
    args: [{ property: 'health:format' }, ['COG']],
  });
});

test('a single facet is not wrapped in and/or', () => {
  const filter = buildFilter(form({ update: 'daily' }));
  assert.equal(filter.op, '=');
});

test('open and closed date ranges', () => {
  assert.equal(buildDatetime('', ''), null);
  assert.equal(
    buildDatetime('2020-01-01', '2023-12-31'),
    '2020-01-01T00:00:00Z/2023-12-31T23:59:59Z',
  );
  assert.equal(buildDatetime('2020-01-01', ''), '2020-01-01T00:00:00Z/..');
  assert.equal(buildDatetime('', '2023-12-31'), '../2023-12-31T23:59:59Z');
  assert.throws(() => buildDatetime('2024-01-01', '2020-01-01'), /Startdatum/);
});

const collection = {
  id: 'eea-pm25-annual-mean',
  title: 'PM2.5',
  description: 'Beschreibung',
  license: 'CC-BY-4.0',
  keywords: ['PM2.5'],
  'health:status': 'completed',
  'health:update_frequency': 'annually',
  'health:representation_type': ['grid'],
  'health:spatial_resolution': 1000,
  'health:temporal_resolution': 'P1Y',
  'health:format': ['COG'],
  extent: {
    spatial: { bbox: [[-25, 34, 45, 72]] },
    temporal: { interval: [['2020-01-01T00:00:00Z', '2023-12-31T23:59:29Z']] },
  },
  assets: {
    data: { href: '/data/cogs/x.tif', title: 'COG' },
    source: { href: 'https://example.org/x.tif', title: 'Original' },
  },
  links: [
    { rel: 'self', href: 'http://localhost:8080/stac/collections/x' },
    { rel: 'via', href: 'https://example.org', title: 'EEA' },
  ],
};

test('summary shows period and German badges', () => {
  const summary = collectionSummary(collection);
  assert.equal(summary.period, '2020–2023');
  assert.deepEqual(summary.badges, ['Raster', 'abgeschlossen', 'jährlich']);
  assert.equal(summary.provider, null);
});

test('details list only the metadata that exists', () => {
  const detail = collectionDetails(collection);
  const names = detail.rows.map(([name]) => name);
  assert.ok(names.includes('Räumliche Auflösung'));
  assert.ok(!names.includes('Maßstab'));
  assert.ok(!names.includes('Einheit'));
  assert.deepEqual(
    Object.fromEntries(detail.rows)['Zeitliche Auflösung'],
    'jährlich (P1Y)',
  );
  assert.deepEqual(detail.links, [
    { label: 'EEA', href: 'https://example.org' },
  ]);
  assert.equal(detail.assets[0].href, null);
  assert.equal(detail.assets[1].href, 'https://example.org/x.tif');
  assert.deepEqual(detail.providers, []);
});
