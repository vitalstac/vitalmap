import { useEffect, useRef, useState } from 'react';
import {
  AttributionControl,
  Map as MapLibreMap,
  NavigationControl,
  setWorkerUrl,
} from 'maplibre-gl';
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import { loadAgentLayerData } from '../lib/agentLayerData.js';
import LayerPanel from './LayerPanel.jsx';
import Legend from './Legend.jsx';

const TILER_URL = (
  import.meta.env.VITE_TILER_URL || 'http://localhost:8082'
).replace(/\/$/, '');
const HOT_DAYS_SOURCE = 'hot-days';
const HOT_DAYS_LAYER = 'hot-days-layer';
const VIRIDIS = ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725'];
const CIVIDIS = ['#00204c', '#414d6b', '#7c7b78', '#bcae6c', '#fee838'];

function bringSearchOutlineToFront(map) {
  const fillId = 'search-outline-fill';
  const lineId = 'search-outline-line';
  if (map.getLayer(fillId)) map.moveLayer(fillId);
  if (map.getLayer(lineId)) map.moveLayer(lineId);
}

function layerIds(layerId) {
  const suffix = layerId.replace(/[^a-zA-Z0-9_-]/g, '-');
  return {
    source: `agent-source-${suffix}`,
    fill: `agent-fill-${suffix}`,
    line: `agent-line-${suffix}`,
    point: `agent-point-${suffix}`,
    raster: `agent-raster-${suffix}`,
  };
}

function removeAgentLayer(map, ids) {
  for (const id of [ids.fill, ids.line, ids.point, ids.raster]) {
    if (map.getLayer(id)) map.removeLayer(id);
  }
  if (map.getSource(ids.source)) map.removeSource(ids.source);
}

function numericRange(features, property) {
  const values = features
    .map((feature) => Number(feature.properties?.[property]))
    .filter(Number.isFinite);
  return values.length ? [Math.min(...values), Math.max(...values)] : null;
}

function numericLabel(value) {
  const match = value.match(/-?\d+(?:[.,]\d+)?/);
  return match ? Number(match[0].replace(',', '.')) : null;
}

function colorExpression(layer, property, dataRange) {
  const classes = layer.legend?.classes || [];
  const fallback = classes[0]?.color_hint || '#0072b2';
  const hasRanges = classes.length > 1 && classes[1].name.match(/\d/);

  if (hasRanges && classes[1].name.includes('bis unter')) {
    return [
      'step',
      ['to-number', ['get', property], 0],
      classes[0].color_hint || fallback,
      ...classes
        .slice(1)
        .flatMap((item) => [
          numericLabel(item.name),
          item.color_hint || fallback,
        ]),
    ];
  }
  if (classes.length) {
    return [
      'match',
      ['get', property],
      ...classes.flatMap((item) => [item.value, item.color_hint || fallback]),
      fallback,
    ];
  }

  const range = layer.legend?.rescale || dataRange;
  if (!range || range[0] === range[1]) return fallback;
  const colors = layer.legend?.colormap === 'cividis' ? CIVIDIS : VIRIDIS;
  const [minimum, maximum] = range;
  const increment = (maximum - minimum) / (colors.length - 1);
  return [
    'interpolate',
    ['linear'],
    ['to-number', ['get', property], minimum],
    ...colors.flatMap((color, index) => [minimum + increment * index, color]),
  ];
}

export default function MapView({
  agentLayers,
  onViewportChange,
  onAgentLayerToggle,
  onAgentLayerRemove,
  zoomRequest,
  searchOutlineBbox,
}) {
  const mapContainer = useRef(null);
  const mapRef = useRef(null);
  const opacityRef = useRef(0.8);
  const [mapLoaded, setMapLoaded] = useState(false);
  const [year, setYear] = useState(2025);
  const [hotDaysVisible, setHotDaysVisible] = useState(false);
  const [opacity, setOpacity] = useState(0.8);
  const [layerError, setLayerError] = useState('');

  useEffect(() => {
    setWorkerUrl(maplibreWorkerUrl);
    const map = new MapLibreMap({
      container: mapContainer.current,
      center: [7.6, 51.96],
      zoom: 6,
      minZoom: 3,
      maxZoom: 16,
      attributionControl: false,
      style: {
        version: 8,
        sources: {
          openstreetmap: {
            type: 'raster',
            tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
            tileSize: 256,
            attribution:
              '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
          },
        },
        layers: [
          {
            id: 'openstreetmap',
            type: 'raster',
            source: 'openstreetmap',
          },
        ],
      },
    });

    mapRef.current = map;

    if (import.meta.env.DEV) {
      window.__vitalmap = window.__vitalmap || {};
      window.__vitalmap.map = map;
    }
    map.addControl(new NavigationControl({ showCompass: false }), 'top-left');
    map.addControl(new AttributionControl({ compact: true }), 'bottom-left');
    function reportViewport() {
      const bounds = map.getBounds();
      onViewportChange?.({
        bbox: [
          bounds.getWest(),
          bounds.getSouth(),
          bounds.getEast(),
          bounds.getNorth(),
        ],
        zoom: map.getZoom(),
      });
    }
    map.once('load', () => {
      setMapLoaded(true);
      reportViewport();
    });
    map.on('moveend', reportViewport);
    map.on('error', (event) => {
      if (event.sourceId === HOT_DAYS_SOURCE) {
        setLayerError(
          'DWD-Kacheln nicht erreichbar. Prüfe, ob der Tiler auf Port 8082 läuft.',
        );
      } else if (event.sourceId?.startsWith('agent-source-')) {
        setLayerError(
          'Eine Datenebene konnte nicht geladen werden. Prüfe die Datenquelle und ihre CORS-Freigabe.',
        );
      }
    });

    return () => {
      map.off('moveend', reportViewport);
      map.remove();
      mapRef.current = null;
    };
  }, [onViewportChange]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded) return undefined;

    if (!hotDaysVisible) {
      if (map.getLayer(HOT_DAYS_LAYER)) map.removeLayer(HOT_DAYS_LAYER);
      if (map.getSource(HOT_DAYS_SOURCE)) map.removeSource(HOT_DAYS_SOURCE);
      return undefined;
    }

    map.addSource(HOT_DAYS_SOURCE, {
      type: 'raster',
      tiles: [
        `${TILER_URL}/collections/dwd-hot-days-annual/items/dwd-hot-days-${year}/tiles/WebMercatorQuad/{z}/{x}/{y}.png?assets=data&rescale=0,50&colormap_name=viridis`,
      ],
      tileSize: 256,
      attribution: 'DWD: Anzahl heißer Tage pro Jahr',
    });
    map.addLayer({
      id: HOT_DAYS_LAYER,
      type: 'raster',
      source: HOT_DAYS_SOURCE,
      paint: { 'raster-opacity': opacityRef.current },
    });
    bringSearchOutlineToFront(map);

    return () => {
      if (map.getLayer(HOT_DAYS_LAYER)) map.removeLayer(HOT_DAYS_LAYER);
      if (map.getSource(HOT_DAYS_SOURCE)) map.removeSource(HOT_DAYS_SOURCE);
    };
  }, [year, hotDaysVisible, mapLoaded]);

  useEffect(() => {
    opacityRef.current = opacity;
    const map = mapRef.current;
    if (map?.getLayer(HOT_DAYS_LAYER)) {
      map.setPaintProperty(HOT_DAYS_LAYER, 'raster-opacity', opacity);
    }
  }, [opacity, mapLoaded]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded || !zoomRequest) return;
    const [west, south, east, north] = zoomRequest.bbox;
    map.fitBounds(
      [
        [west, south],
        [east, north],
      ],
      { padding: 48, duration: 700 },
    );
  }, [mapLoaded, zoomRequest]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded) return undefined;

    const sourceId = 'search-outline-source';
    const fillId = 'search-outline-fill';
    const lineId = 'search-outline-line';

    const remove = () => {
      if (map.getLayer(fillId)) map.removeLayer(fillId);
      if (map.getLayer(lineId)) map.removeLayer(lineId);
      if (map.getSource(sourceId)) map.removeSource(sourceId);
    };

    remove();
    if (!searchOutlineBbox) return remove;

    const [west, south, east, north] = searchOutlineBbox;
    const feature = {
      type: 'Feature',
      properties: {},
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [west, south],
            [east, south],
            [east, north],
            [west, north],
            [west, south],
          ],
        ],
      },
    };

    map.addSource(sourceId, {
      type: 'geojson',
      data: { type: 'FeatureCollection', features: [feature] },
    });
    map.addLayer({
      id: fillId,
      type: 'fill',
      source: sourceId,
      paint: {
        'fill-color': '#f97316',
        'fill-opacity': 0.06,
      },
    });
    map.addLayer({
      id: lineId,
      type: 'line',
      source: sourceId,
      paint: {
        'line-color': '#f97316',
        'line-opacity': 0.9,
        'line-width': 2,
      },
    });

    return remove;
  }, [mapLoaded, searchOutlineBbox]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded) return undefined;

    let cancelled = false;
    const installed = [];
    async function addLayers() {
      for (const layer of agentLayers.filter((item) => item.visible)) {
        const ids = layerIds(layer.layer_id);
        installed.push(ids);
        try {
          if (layer.representation_type === 'grid') {
            map.addSource(ids.source, {
              type: 'raster',
              tiles: [
                layer.source.time_urls?.[layer.selectedTime] ||
                  layer.source.url,
              ],
              tileSize: 256,
            });
            map.addLayer({
              id: ids.raster,
              type: 'raster',
              source: ids.source,
              paint: {
                'raster-opacity': layer.opacity ?? 0.8,
              },
            });
            bringSearchOutlineToFront(map);
            continue;
          }

          const data = await loadAgentLayerData(layer);
          if (cancelled) return;

          const valueProperty =
            layer.representation_type === 'timeSeries'
              ? '__vitalmap_value'
              : layer.source.value_property;
          const range = valueProperty
            ? numericRange(data.features, valueProperty)
            : null;
          const color = valueProperty
            ? colorExpression(layer, valueProperty, range)
            : layer.legend?.classes?.[0]?.color_hint || '#0072b2';
          const opacity = layer.opacity ?? 0.8;

          map.addSource(ids.source, { type: 'geojson', data });
          map.addLayer({
            id: ids.fill,
            type: 'fill',
            source: ids.source,
            paint: {
              'fill-color': color,
              'fill-opacity': opacity,
              'fill-outline-color': '#334155',
            },
          });
          map.addLayer({
            id: ids.line,
            type: 'line',
            source: ids.source,
            paint: {
              'line-color': color,
              'line-opacity': opacity,
              'line-width': 1.5,
            },
          });
          if (
            data.features.some(
              (feature) =>
                feature.geometry?.type === 'Point' ||
                feature.geometry?.type === 'MultiPoint',
            )
          ) {
            map.addLayer({
              id: ids.point,
              type: 'circle',
              source: ids.source,
              paint: {
                'circle-color': color,
                'circle-opacity': opacity,
                'circle-radius': 5,
                'circle-stroke-color': '#fff',
                'circle-stroke-width': 1,
              },
            });
          }

          bringSearchOutlineToFront(map);
        } catch (error) {
          if (!cancelled) {
            removeAgentLayer(map, ids);
            setLayerError(
              `${layer.title} konnte nicht geladen werden: ${error.message}`,
            );
          }
        }
      }
    }

    setLayerError('');
    addLayers();
    return () => {
      cancelled = true;
      installed.forEach((ids) => removeAgentLayer(map, ids));
    };
  }, [agentLayers, mapLoaded]);

  function changeYear(nextYear) {
    setLayerError('');
    setYear(nextYear);
  }

  function toggleHotDays(visible) {
    setLayerError('');
    setHotDaysVisible(visible);
  }

  return (
    <main className="map" aria-label="Karte">
      <div ref={mapContainer} className="map-canvas" />
      {layerError && (
        <p className="map-status" role="status">
          {layerError}
        </p>
      )}
      <LayerPanel
        year={year}
        onYearChange={changeYear}
        hotDaysVisible={hotDaysVisible}
        onHotDaysChange={toggleHotDays}
        opacity={opacity}
        onOpacityChange={setOpacity}
        agentLayers={agentLayers}
        onAgentLayerToggle={onAgentLayerToggle}
        onAgentLayerRemove={onAgentLayerRemove}
      />
      <Legend
        year={year}
        hotDaysVisible={hotDaysVisible}
        agentLayers={agentLayers}
      />
    </main>
  );
}
