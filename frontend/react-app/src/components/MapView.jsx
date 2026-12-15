import { useEffect, useRef, useState } from 'react';
import {
  AttributionControl,
  Map as MapLibreMap,
  NavigationControl,
} from 'maplibre-gl';
import LayerPanel from './LayerPanel.jsx';
import Legend from './Legend.jsx';

const TILER_URL = (
  import.meta.env.VITE_TILER_URL || 'http://localhost:8082'
).replace(/\/$/, '');
const HOT_DAYS_SOURCE = 'hot-days';
const HOT_DAYS_LAYER = 'hot-days-layer';

export default function MapView() {
  const mapContainer = useRef(null);
  const mapRef = useRef(null);
  const opacityRef = useRef(0.8);
  const [mapLoaded, setMapLoaded] = useState(false);
  const [year, setYear] = useState(2025);
  const [hotDaysVisible, setHotDaysVisible] = useState(true);
  const [opacity, setOpacity] = useState(0.8);
  const [layerError, setLayerError] = useState('');

  useEffect(() => {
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
    map.addControl(new NavigationControl({ showCompass: false }), 'top-left');
    map.addControl(new AttributionControl({ compact: true }), 'bottom-left');
    map.once('load', () => setMapLoaded(true));
    map.on('error', (event) => {
      if (event.sourceId === HOT_DAYS_SOURCE) {
        setLayerError(
          'DWD-Kacheln nicht erreichbar. Prüfe, ob der Tiler auf Port 8082 läuft.',
        );
      }
    });

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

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
      />
      <Legend year={year} />
    </main>
  );
}
