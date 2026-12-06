import type { ChatMessage } from "@/lib/store";

function Answer({ message }: { message: ChatMessage }) {
  const response = message.response;
  // A reply the model wrote about the data reads as an answer; only the "try asking" help is a hint.
  const hint = response !== undefined && !response.understood && response.source !== "llm";

  return (
    <li className="chat-in flex flex-col items-start gap-1.5">
      <p
        className={`max-w-[88%] rounded-card rounded-bl-sm px-3.5 py-2.5 text-sm leading-relaxed break-words whitespace-pre-wrap ${
          hint ? "border border-dashed border-line bg-page text-muted" : "bg-panel text-ink"
        }`}
      >
        {message.content}
      </p>
      {response && response.understood && (
        <div className="flex max-w-[88%] flex-wrap items-center gap-1.5 pl-1">
          {response.change && (
            <span className="rounded-full border border-line px-2.5 py-0.5 text-xs text-ink">
              {response.change.label}
            </span>
          )}
        </div>
      )}
    </li>
  );
}

function Question({ message }: { message: ChatMessage }) {
  return (
    <li className="chat-in flex justify-end">
      <p className="max-w-[88%] rounded-card rounded-br-sm bg-primary px-3.5 py-2.5 text-sm leading-relaxed break-words whitespace-pre-wrap text-white">
        {message.content}
      </p>
    </li>
  );
}

function Pending() {
  return (
    <li className="chat-in flex justify-start">
      <p className="flex items-center gap-1 rounded-card rounded-bl-sm bg-panel px-3.5 py-3.5">
        <span className="sr-only">Working out the answer</span>
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            aria-hidden
            className="chat-dot h-1.5 w-1.5 rounded-full bg-muted"
            style={{ animationDelay: `${i * 160}ms` }}
          />
        ))}
      </p>
    </li>
  );
}

export function Messages({ messages, asking }: { messages: ChatMessage[]; asking: boolean }) {
  return (
    <ol className="flex flex-col gap-3">
      {messages.map((message) =>
        message.role === "user" ? (
          <Question key={message.id} message={message} />
        ) : (
          <Answer key={message.id} message={message} />
        ),
      )}
      {asking && <Pending />}
    </ol>
  );
}
