"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { useForecast } from "@/lib/store";
import { Messages } from "./Messages";
import { ScenarioCard } from "./ScenarioCard";

// Motion for this panel only: a short fade/slide for new content and the pending dots.
const motion = `
@keyframes chat-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
@keyframes chat-dot { 0%, 80%, 100% { opacity: 0.25; } 40% { opacity: 1; } }
.chat-in { animation: chat-in 200ms ease-out both; }
.chat-dot { animation: chat-dot 1.2s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) {
  .chat-in { animation: none; }
  .chat-dot { animation: none; opacity: 0.6; }
}
`;

function SuggestedQuestions({
  questions,
  compact,
  disabled,
  onPick,
}: {
  questions: string[] | null;
  compact: boolean;
  disabled: boolean;
  onPick: (question: string) => void;
}) {
  const size = compact ? "px-3 py-1 text-xs" : "px-4 py-2 text-sm";

  if (questions === null) {
    return (
      <div aria-hidden className={`flex ${compact ? "flex-wrap gap-1.5" : "flex-col flex-wrap items-start gap-2"}`}>
        {["w-56", "w-48", "w-64"].map((width) => (
          <span key={width} className={`${compact ? "h-6" : "h-9"} ${width} shrink-0 animate-pulse rounded-full bg-panel`} />
        ))}
      </div>
    );
  }

  return (
    <ul
      aria-label="Suggested questions"
      className={`flex ${compact ? "flex-wrap gap-1.5" : "flex-col flex-wrap items-start gap-2"}`}
    >
      {questions.map((question) => (
        <li key={question} className="min-w-0">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(question)}
            className={`rounded-full border border-line bg-page text-left text-ink transition-colors duration-150 hover:border-ink hover:bg-panel focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-line disabled:hover:bg-page ${size}`}
          >
            {question}
          </button>
        </li>
      ))}
    </ul>
  );
}

export function ChatPanel() {
  const { summary, scenario, messages, asking, resetting, askQuestion, resetScenario } = useForecast();
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const questions = summary ? summary.suggested_questions : null;
  const started = messages.length > 0;
  // Once the conversation is going, offer only the suggestions not asked yet, so the
  // next one is always in view.
  const asked = new Set(messages.filter((message) => message.role === "user").map((message) => message.content));
  const remaining = questions ? questions.filter((question) => !asked.has(question)) : null;
  const canReset = (scenario !== null || started) && !resetting && !asking;
  const canSend = draft.trim() !== "" && !asking;

  // Keep the newest message (or the pending bubble) in view.
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
  }, [messages.length, asking]);

  function send(question: string) {
    if (asking || question.trim() === "") return;
    void askQuestion(question);
    inputRef.current?.focus();
  }

  function reset() {
    void resetScenario();
    inputRef.current?.focus();
  }

  return (
    <aside
      aria-labelledby="chat-panel-heading"
      className="flex h-full min-h-0 flex-col gap-4 rounded-card border border-line bg-page p-5"
    >
      <style href="chat-panel-motion" precedence="default">
        {motion}
      </style>

      <header className="flex shrink-0 items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="chat-panel-heading" className="headline text-2xl">
            <span className="text-lead">Ask</span>
            <span className="text-rest"> what if</span>
          </h2>
          <p className="mt-1.5 text-sm text-muted">Change one thing and see what it does to your runway.</p>
        </div>
        <Button
          variant="ghost"
          onClick={reset}
          disabled={!canReset}
          aria-busy={resetting}
          className="h-8! shrink-0 px-3! text-xs! whitespace-nowrap"
        >
          {resetting ? "Resetting…" : "Back to baseline"}
        </Button>
      </header>

      {scenario && <ScenarioCard scenario={scenario} />}

      <div
        ref={listRef}
        role="log"
        aria-live="polite"
        aria-label="Conversation"
        tabIndex={0}
        className="-mx-2 min-h-0 flex-1 overflow-y-auto px-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        {started || asking ? (
          <Messages messages={messages} asking={asking} />
        ) : (
          <div className="flex flex-col gap-3 pt-1">
            <p className="text-sm text-ink">Start with one of these, or type your own below.</p>
            <SuggestedQuestions questions={questions} compact={false} disabled={asking} onPick={send} />
          </div>
        )}
      </div>

      <div className="flex shrink-0 flex-col gap-3">
        {started && (remaining === null || remaining.length > 0) && (
          <SuggestedQuestions questions={remaining} compact disabled={asking} onPick={send} />
        )}
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (!canSend) return;
            send(draft);
            setDraft("");
          }}
        >
          <label htmlFor="chat-panel-question" className="sr-only">
            Ask a what-if question
          </label>
          <input
            id="chat-panel-question"
            ref={inputRef}
            type="text"
            autoComplete="off"
            placeholder="What if…"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            className="h-10 min-w-0 flex-1 rounded-btn border border-line bg-page px-3 text-sm text-ink transition-colors duration-150 placeholder:text-muted hover:border-muted focus:border-ink focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          />
          <Button type="submit" disabled={!canSend} aria-busy={asking}>
            Ask
          </Button>
        </form>
      </div>
    </aside>
  );
}
