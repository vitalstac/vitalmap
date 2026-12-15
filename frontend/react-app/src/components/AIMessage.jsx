import StacRequest from "./StacRequest";

export default function AIMessage({ message }) {
    const { before, bold, after, request, sources } = message;

    return (
        <article className="ai-card">
          <span className="tag">KI-generiert</span>
          <p>
            {before}
            <strong>{bold}</strong>
            {after}
          </p>
    
          <StacRequest request={request} />
    
          <p className="sources">
            Quellen:{" "}
            {sources.map((s) => (
              <a key={s.id} href={s.href}>{s.id} ↗</a>
            ))}
          </p>
        </article>
      );
    }