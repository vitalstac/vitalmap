import Papa from 'papaparse';

const WORLD_RECT = { minX: -180, minY: -90, maxX: 180, maxY: 90 };

async function fetchGeoJSON(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Datenquelle antwortet mit HTTP ${response.status}`);
  }
  const data = await response.json();
  if (data.type === 'Feature') {
    return { type: 'FeatureCollection', features: [data] };
  }
  if (data.type !== 'FeatureCollection' || !Array.isArray(data.features)) {
    throw new Error('Datenquelle enthält keine GeoJSON-FeatureCollection');
  }
  return data;
}

async function fetchVector(layer) {
  if (layer.source.format === 'flatgeobuf') {
    const { geojson: flatgeobufGeoJSON } = await import('flatgeobuf');
    const features = [];
    for await (const feature of flatgeobufGeoJSON.deserialize(
      layer.source.url,
      { rect: WORLD_RECT },
    )) {
      features.push(feature);
    }
    return { type: 'FeatureCollection', features };
  }
  return fetchGeoJSON(layer.source.url);
}

function normalizedKey(value) {
  return String(value ?? '').trim();
}

async function fetchTimeSeries(layer, selectedTime) {
  const { url, locations_url, join_column, time_column, value_column } =
    layer.source;
  if (!locations_url || !join_column || !time_column || !value_column) {
    throw new Error(
      'Zeitreihe enthält keine vollständigen Verknüpfungsspalten',
    );
  }

  const [csvResponse, locations] = await Promise.all([
    fetch(url),
    fetchGeoJSON(locations_url),
  ]);
  if (!csvResponse.ok) {
    throw new Error(`CSV-Datenquelle antwortet mit HTTP ${csvResponse.status}`);
  }

  const parsed = Papa.parse(await csvResponse.text(), {
    header: true,
    skipEmptyLines: true,
    dynamicTyping: false,
  });
  if (parsed.errors.length > 0) {
    throw new Error(
      `CSV konnte nicht gelesen werden: ${parsed.errors[0].message}`,
    );
  }

  const rows = parsed.data.filter(
    (row) => row[time_column] && row[join_column] && row[value_column] !== '',
  );
  const availableTimes = [
    ...new Set(rows.map((row) => row[time_column])),
  ].sort();
  const time =
    selectedTime &&
    availableTimes.find((candidate) => candidate.startsWith(selectedTime))
      ? availableTimes.find((candidate) => candidate.startsWith(selectedTime))
      : selectedTime
        ? null
        : availableTimes.at(-1);
  if (!time) {
    throw new Error(
      selectedTime
        ? `Für den Zeitraum ${selectedTime} liegen keine Daten vor`
        : 'Die CSV enthält keine auswertbaren Zeitpunkte',
    );
  }

  const values = new Map();
  for (const row of rows) {
    if (row[time_column] !== time) continue;
    const value = Number(String(row[value_column]).replace(',', '.'));
    if (Number.isFinite(value)) {
      values.set(normalizedKey(row[join_column]), value);
    }
  }

  let matchedFeatures = 0;
  const features = locations.features.map((feature) => {
    const value = values.get(normalizedKey(feature.properties?.[join_column]));
    if (value !== undefined) matchedFeatures += 1;
    return {
      ...feature,
      properties: { ...feature.properties, __vitalmap_value: value },
    };
  });
  if (matchedFeatures === 0) {
    throw new Error(
      `CSV und Geometrien lassen sich nicht über ${join_column} verknüpfen`,
    );
  }

  return { type: 'FeatureCollection', features };
}

export async function loadAgentLayerData(layer) {
  if (layer.representation_type === 'vector') return fetchVector(layer);
  if (layer.representation_type === 'timeSeries') {
    return fetchTimeSeries(layer, layer.selectedTime);
  }
  throw new Error(`Unbekannter Layer-Typ: ${layer.representation_type}`);
}
