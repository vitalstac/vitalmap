import { useCallback, useMemo, useState } from 'react';
import Header from './components/Header.jsx';
import ChatPanel from './components/ChatPanel.jsx';
import SearchPanel from './components/SearchPanel.jsx';
import MapView from './components/MapView.jsx';
import TimeSeriesPanel from './components/TimeSeriesPanel.jsx';
import ResultsPanel from './components/ResultsPanel.jsx';
import { buildContext } from './lib/agentChat.js';

export default function App() {
  const [mode, setMode] = useState('assistant');
  const [resultsOpen, setResultsOpen] = useState(false);
  const [agentLayers, setAgentLayers] = useState([]);
  const [zoomRequest, setZoomRequest] = useState(null);
  const [viewport, setViewport] = useState({
    bbox: [-180, -90, 180, 90],
    zoom: 0,
  });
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
          <SearchPanel />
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
      />
      <TimeSeriesPanel />

      <ResultsPanel
        open={resultsOpen}
        onToggle={() => setResultsOpen((v) => !v)}
      />
    </div>
  );
}
