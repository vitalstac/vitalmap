import { useCallback, useRef, useState } from 'react';
import {
  INITIAL_FORM,
  fetchCollections,
  searchCollections,
} from './stacSearch.js';

const IDLE = {
  status: 'idle',
  collections: [],
  request: null,
  url: null,
  paging: { next: null, prev: null },
  error: '',
};

export function useCollectionSearch() {
  const [form, setForm] = useState(INITIAL_FORM);
  const [state, setState] = useState(IDLE);
  const [selectedId, setSelectedId] = useState(null);
  const controllerRef = useRef(null);

  const updateForm = useCallback((patch) => {
    setForm((current) => ({ ...current, ...patch }));
  }, []);

  const resetForm = useCallback(() => setForm(INITIAL_FORM), []);

  const run = useCallback(
    async (bbox) => {
      controllerRef.current?.abort();
      const controller = new AbortController();
      controllerRef.current = controller;

      setSelectedId(null);
      setState((current) => ({ ...current, status: 'loading', error: '' }));
      try {
        const result = await searchCollections(form, bbox, {
          signal: controller.signal,
        });
        setState({ status: 'done', error: '', ...result });
      } catch (error) {
        if (error.name === 'AbortError') return;
        setState({
          status: 'error',
          collections: [],
          request: null,
          url: null,
          paging: { next: null, prev: null },
          error: error.message,
        });
      }
    },
    [form],
  );

  const goTo = useCallback(async (href) => {
    if (!href) return;

    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setSelectedId(null);
    setState((current) => ({ ...current, status: 'loading', error: '' }));
    try {
      const result = await fetchCollections(href, {
        signal: controller.signal,
      });
      setState({ status: 'done', error: '', ...result });
    } catch (error) {
      if (error.name === 'AbortError') return;
      setState({
        status: 'error',
        collections: [],
        request: null,
        url: null,
        paging: { next: null, prev: null },
        error: error.message,
      });
    }
  }, []);

  return {
    form,
    updateForm,
    resetForm,
    run,
    goTo,
    state,
    selectedId,
    selectCollection: setSelectedId,
  };
}
