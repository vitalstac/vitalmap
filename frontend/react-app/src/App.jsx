import { useCallback, useMemo, useState } from 'react';
import Header from './components/Header.jsx';
import ChatPanel from './components/ChatPanel.jsx';
import SearchPanel from './components/SearchPanel.jsx';
import MapView from './components/MapView.jsx';
import TimeSeriesPanel from './components/TimeSeriesPanel.jsx';
import ResultsPanel from './components/ResultsPanel.jsx';
import { buildContext } from './lib/agentChat.js';
import { useCollectionSearch } from './lib/useCollectionSearch.js';

const TILER_URL = (
  import.meta.env.VITE_TILER_URL || 'http://localhost:8082'
).replace(/\/$/, '');
const PUBLIC_DATA_URL = (
  import.meta.env.VITE_PUBLIC_DATA_URL || 'http://localhost:8000/assets'
).replace(/\/$/, '');

const INITIAL_LAYERS = [
  {
    layer_id: 'preset-worldpop-deu',
    collection_id: 'worldpop-deu-population',
    title: 'Bevölkerung (WorldPop)',
    representation_type: 'grid',
    visible: false,
    opacity: 0.8,
    source: {
      url: `${TILER_URL}/collections/worldpop-deu-population/items/worldpop-deu-2020/tiles/WebMercatorQuad/{z}/{x}/{y}.png?assets=data&rescale=0,500&colormap_name=viridis`,
    },
    legend: {
      title: 'Bevölkerung · 2020',
      unit: 'Einwohner pro 100 × 100 m',
      //rescale:,
      colormap: 'viridis',
      source: 'WorldPop',
    },
  },
  {
    layer_id: 'preset-rki-covid19',
    collection_id: 'rki-covid19-incidence-districts',
    title: 'COVID-19-Inzidenz (RKI)',
    representation_type: 'timeSeries',
    selectedTime: '2022-03-01',
    visible: false,
    opacity: 0.8,
    source: {
      url: `${PUBLIC_DATA_URL}/tables/d4/incidence.csv`,
      locations_url: `${PUBLIC_DATA_URL}/vectors/d4/districts.geojson`,
      join_column: 'ags',
      time_column: 'datum',
      value_column: 'inzidenz',
    },
    legend: {
      title: 'COVID-19-Inzidenz',
      unit: '7-Tage-Inzidenz pro 100.000 Einw.',
      //rescale:,
      colormap: 'viridis',
      source: 'Robert Koch-Institut (RKI)',
    },
  },
  {
    layer_id: 'preset-inkar-gp',
    collection_id: 'inkar-gp-density-districts',
    title: 'Hausärztedichte (INKAR)',
    representation_type: 'vector',
    visible: false,
    opacity: 0.8,
    source: {
      url: `${PUBLIC_DATA_URL}/vectors/d5/inkar_gp_density.fgb`,
      format: 'flatgeobuf',
      value_property: 'gp_per_100k',
    },
    legend: {
      title: 'Hausärztedichte · 2022',
      unit: 'Hausärzte je 100.000 Einwohner',
      //rescale:,
      colormap: 'viridis',
      source: 'Deutschlandatlas / BKG VG250',
    },
  },
  {
    layer_id: 'preset-osm-hospitals',
    collection_id: 'osm-hospitals-nrw',
    title: 'Krankenhäuser (OSM, NRW)',
    representation_type: 'vector',
    visible: false,
    opacity: 0.9,
    source: {
      url: `${PUBLIC_DATA_URL}/vectors/d6/hospitals.geojson`,
      format: 'GeoJSON',
    },
    legend: {
      title: 'Krankenhäuser (NRW)',
      unit: 'Standorte (Punktgeometrien)',
      classes: [
        {
          value: 'hospital',
          name: 'Krankenhaus',
          color_hint: '#d9534f',
        },
      ],
      source: 'OpenStreetMap-Mitwirkende',
    },
  },
];

export default function App() {
  const [mode, setMode] = useState('assistant');
  const [resultsOpen, setResultsOpen] = useState(false);
  const [agentLayers, setAgentLayers] = useState(INITIAL_LAYERS);
  const [zoomRequest, setZoomRequest] = useState(null);
  const [viewport, setViewport] = useState({
    bbox: [-180, -90, 180, 90],
    zoom: 0,
  });
  const search = useCollectionSearch();
  const selectedSearchBbox = useMemo(() => {
    const collection = search.state.collections.find(
      (c) => c.id === search.selectedId,
    );
    const bbox = collection?.extent?.spatial?.bbox?.[0];
    if (!Array.isArray(bbox) || bbox.length < 4) return null;
    const [west, south, east, north] = bbox.map((value) => Number(value));
    if (![west, south, east, north].every(Number.isFinite)) return null;
    return [west, south, east, north];
  }, [search.selectedId, search.state.collections]);

  const handleSelectSearchResult = useCallback(
    (id) => {
      search.selectCollection(id);
      if (!id) return;

      const collection = search.state.collections.find((c) => c.id === id);
      const bbox = collection?.extent?.spatial?.bbox?.[0];
      if (!Array.isArray(bbox) || bbox.length < 4) return;
      const [west, south, east, north] = bbox.map((value) => Number(value));
      if (![west, south, east, north].every(Number.isFinite)) return;

      setZoomRequest({ bbox: [west, south, east, north], id: Date.now() });
    },
    [search],
  );
  const chatContext = useMemo(
    () =>
      buildContext({
        ...viewport,
        layers: agentLayers
          .filter((layer) => layer.visible)
          .map((layer) => layer.layer_id),
        datasets: [
          ...new Set(
            agentLayers
              .filter((layer) => layer.visible)
              .map((layer) => layer.collection_id),
          ),
        ],
        datetime:
          agentLayers.find((layer) => layer.visible && layer.selectedTime)
            ?.selectedTime ?? null,
      }),
    [agentLayers, viewport],
  );

  const handleViewportChange = useCallback((nextViewport) => {
    setViewport(nextViewport);
  }, []);

  const handleSearch = () => {
    setResultsOpen(true);
    search.run(viewport.bbox);
  };

  const handleMapAction = useCallback((event) => {
    if (!event?.action || !event.params) return 'Ungültige Kartenaktion.';
    const { action, params } = event;

    if (action === 'add_layer') {
      if (!params.layer_id || !params.representation_type || !params.source) {
        return 'Der Agent hat eine unvollständige Ebenenbeschreibung geliefert.';
      }
      setAgentLayers((current) => [
        ...current.filter((layer) => layer.layer_id !== params.layer_id),
        { ...params, visible: true },
      ]);
      return null;
    }
    if (action === 'remove_layer') {
      setAgentLayers((current) =>
        current.filter((layer) => layer.layer_id !== params.layer_id),
      );
      return null;
    }
    if (action === 'zoom_to') {
      if (
        !Array.isArray(params.bbox) ||
        params.bbox.length !== 4 ||
        !params.bbox.every(Number.isFinite)
      ) {
        return 'Der Agent hat keinen gültigen Kartenausschnitt geliefert.';
      }
      setZoomRequest({ bbox: params.bbox, id: Date.now() });
      return null;
    }
    if (action === 'set_time') {
      setAgentLayers((current) =>
        current.map((layer) =>
          layer.representation_type === 'timeSeries' ||
          layer.source.time_urls?.[params.datetime]
            ? { ...layer, selectedTime: params.datetime }
            : layer,
        ),
      );
      return null;
    }
    return 'Diese Kartenaktion wird noch nicht unterstützt.';
  }, []);

  return (
    <div className="app" data-results={resultsOpen ? 'open' : 'closed'}>
      <Header mode={mode} onModeChange={setMode} />

      <div className="area-left" id="left-panel" role="tabpanel">
        {mode === 'assistant' ? (
          <ChatPanel context={chatContext} onMapAction={handleMapAction} />
        ) : (
          <SearchPanel
            form={search.form}
            onFormChange={search.updateForm}
            onReset={search.resetForm}
            onSearch={handleSearch}
            search={search.state}
          />
        )}
      </div>

      <MapView
        agentLayers={agentLayers}
        onViewportChange={handleViewportChange}
        onAgentLayerToggle={(layerId, visible) =>
          setAgentLayers((current) =>
            current.map((layer) =>
              layer.layer_id === layerId ? { ...layer, visible } : layer,
            ),
          )
        }
        onAgentLayerRemove={(layerId) =>
          setAgentLayers((current) =>
            current.filter((layer) => layer.layer_id !== layerId),
          )
        }
        zoomRequest={zoomRequest}
        searchOutlineBbox={selectedSearchBbox}
      />
      <TimeSeriesPanel />

      <ResultsPanel
        open={resultsOpen}
        onToggle={() => setResultsOpen((v) => !v)}
        search={search.state}
        selectedId={search.selectedId}
        onSelect={handleSelectSearchResult}
        onPage={search.goTo}
      />
    </div>
  );
}
