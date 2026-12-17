import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { loadAgentLayerData } from '../src/lib/agentLayerData.js';

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

test('joins the latest time-series values to GeoJSON features', async () => {
  globalThis.fetch = async (url) => {
    if (url === 'https://data.test/incidence.csv') {
      return new Response(
        'ags,datum,inzidenz\n01001,2024-01-01,3\n01001,2024-01-08,4.5\n',
        { status: 200 },
      );
    }
    return new Response(
      JSON.stringify({
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            properties: { ags: '01001' },
            geometry: { type: 'Point', coordinates: [0, 0] },
          },
        ],
      }),
      { status: 200 },
    );
  };

  const result = await loadAgentLayerData({
    representation_type: 'timeSeries',
    source: {
      url: 'https://data.test/incidence.csv',
      locations_url: 'https://data.test/locations.geojson',
      join_column: 'ags',
      time_column: 'datum',
      value_column: 'inzidenz',
    },
  });

  assert.equal(result.features[0].properties.__vitalmap_value, 4.5);
});

test('reports when CSV keys do not match location features', async () => {
  globalThis.fetch = async (url) => {
    if (url.endsWith('.csv')) {
      return new Response('ags,datum,value\n01001,2024-01-01,3\n', {
        status: 200,
      });
    }
    return new Response(
      JSON.stringify({
        type: 'FeatureCollection',
        features: [
          {
            type: 'Feature',
            properties: { ags: '01002' },
            geometry: { type: 'Point', coordinates: [0, 0] },
          },
        ],
      }),
      { status: 200 },
    );
  };

  await assert.rejects(
    loadAgentLayerData({
      representation_type: 'timeSeries',
      source: {
        url: 'https://data.test/incidence.csv',
        locations_url: 'https://data.test/locations.geojson',
        join_column: 'ags',
        time_column: 'datum',
        value_column: 'value',
      },
    }),
    /lassen sich nicht über ags verknüpfen/,
  );
});

test('loads FlatGeobuf using a spatial rectangle', async () => {
  globalThis.fetch = async () => {
    throw new Error('FlatGeobuf request reached fetch');
  };

  await assert.rejects(
    loadAgentLayerData({
      representation_type: 'vector',
      source: {
        url: 'https://data.test/districts.fgb',
        format: 'flatgeobuf',
      },
    }),
    /FlatGeobuf request reached fetch/,
  );
});
