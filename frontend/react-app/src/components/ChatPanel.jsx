import { useEffect, useRef, useState } from 'react';
import AiMessage from './AIMessage.jsx';
import ExampleQuestions from './ExampleQuestions.jsx';
import { initialMessages } from '../data/mock.js';
import {
  AgentUnavailableError,
  newSessionId,
  streamAgentChat,
} from '../lib/agentChat.js';

const TEXT = {
  unavailable:
    'Der KI-Assistent ist gerade nicht erreichbar. Bitte prüfen Sie, ob der Agent läuft, und versuchen Sie es erneut.',
  rejected:
    'Der KI-Assistent hat die Anfrage abgelehnt. Bitte formulieren Sie die Frage anders.',
  interrupted:
    'Die Verbindung zum KI-Assistenten wurde unterbrochen. Bitte versuchen Sie es erneut.',
  working: 'Der Assistent arbeitet …',
};

function failureFor(err) {
  if (err instanceof AgentUnavailableError) {
    const rejected = err.status >= 400 && err.status < 500;
    return {
      text: rejected ? TEXT.rejected : TEXT.unavailable,
      retryable: !rejected,
    };
  }
  return { text: TEXT.unavailable, retryable: true };
}

export default function ChatPanel({ context, onMapAction }) {
  const [messages, setMessages] = useState(initialMessages);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [sessionId] = useState(newSessionId);
  const nextId = useRef(1);
  const abortRef = useRef(null);
  const scrollRef = useRef(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  async function ask(text) {
    if (busy) return;
    const assistantId = nextId.current++;
    const controller = new AbortController();
    abortRef.current = controller;

    setMessages((m) => [
      ...m,
      { id: nextId.current++, role: 'user', text },
      {
        id: assistantId,
        role: 'assistant',
        text: '',
        status: '',
        pending: true,
      },
    ]);
    setBusy(true);

    const patch = (fn) =>
      setMessages((m) => m.map((x) => (x.id === assistantId ? fn(x) : x)));

    let finished = false;
    let failure = null;
    try {
      for await (const { event, data } of streamAgentChat(
        { sessionId, message: text, lang: 'de', context },
        controller.signal,
      )) {
        if (event === 'status') {
          patch((x) => ({ ...x, status: data.message }));
        } else if (event === 'token') {
          patch((x) => ({ ...x, text: x.text + data.text }));
        } else if (event === 'clarify') {
          setMessages((m) => [
            ...m,
            { id: nextId.current++, role: 'clarify', ...data },
          ]);
        } else if (event === 'done') {
          // The checked answer replaces the streamed draft.
          patch((x) => ({
            ...x,
            text: data.answer,
            status: '',
            pending: false,
            citations: data.grounding.citations,
          }));
          finished = true;
        } else if (event === 'error') {
          failure = { text: data.message, retryable: data.retryable };
          finished = true;
        } else if (event === 'map_action') {
          const message = onMapAction?.(data);
          if (message) patch((x) => ({ ...x, status: message }));
        }
      }
      if (!finished) failure = { text: TEXT.interrupted, retryable: true };
    } catch (err) {
      if (controller.signal.aborted) return;
      failure = failureFor(err);
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }

    if (failure) {
      // Drop the unchecked draft and show the error instead.
      setMessages((m) => [
        ...m.filter((x) => x.id !== assistantId),
        {
          id: nextId.current++,
          role: 'error',
          text: failure.text,
          retry: failure.retryable ? text : null,
        },
      ]);
    }
  }

  function send(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput('');
    ask(text);
  }

  return (
    <section className="panel" aria-labelledby="chat-title">
      <h2 id="chat-title" className="panel-title">
        KI-Assistent
      </h2>

      <div className="chat-scroll" aria-live="polite" ref={scrollRef}>
        {messages.map((m) => {
          if (m.role === 'user') {
            return (
              <div key={m.id} className="bubble-user">
                {m.text}
              </div>
            );
          }
          if (m.role === 'error') {
            return (
              <div key={m.id} className="bubble-error" role="alert">
                <p>{m.text}</p>
                {m.retry && (
                  <button
                    type="button"
                    className="btn small"
                    disabled={busy}
                    onClick={() => ask(m.retry)}
                  >
                    Erneut versuchen
                  </button>
                )}
              </div>
            );
          }
          if (m.role === 'clarify') {
            return (
              <div key={m.id} className="ai-card">
                <p>{m.question}</p>
                <ul className="clarify-options">
                  {m.options.map((o) => (
                    <li key={o.id}>
                      <button
                        type="button"
                        className="chip"
                        disabled={busy}
                        onClick={() => ask(o.label)}
                      >
                        {o.label}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            );
          }
          if (m.role == 'ai') {
            return <AiMessage key={m.id} message={m} />;
          }
          return (
            <div key={m.id} className="ai-card">
              {m.text ? (
                <p className="ai-text">{m.text}</p>
              ) : (
                <p className="ai-status">{m.status || TEXT.working}</p>
              )}
              {m.text && m.pending && m.status && (
                <p className="ai-status">{m.status}</p>
              )}
              {m.citations?.length > 0 && (
                <p className="sources">Quellen: {m.citations.join(', ')}</p>
              )}
            </div>
          );
        })}

        <ExampleQuestions onPick={setInput} />
      </div>

      <form className="chat-input" onSubmit={send}>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Frage stellen …"
          aria-label="Frage stellen"
          maxLength={2000}
        />
        <button type="submit" className="btn" disabled={busy || !input.trim()}>
          Senden
        </button>
      </form>
    </section>
  );
}
