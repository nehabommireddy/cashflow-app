"use client";

// Shared dashboard state. The dashboard page wraps itself in <ForecastProvider>; the
// chart, the runway header, and the chat panel all read from useForecast(). Asking a
// question or resetting refetches the forecast and summary, so every component sees the
// same numbers.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import * as api from "./api";
import type { AskResponse, ChatTurn, Days, ForecastResponse, ScenarioState, Summary } from "./types";

export interface ChatMessage extends ChatTurn {
  id: string;
  /** Set on assistant messages that came from /ask. */
  response?: AskResponse;
}

interface ForecastState {
  days: Days;
  setDays: (days: Days) => void;
  summary: Summary | null;
  forecast: ForecastResponse | null;
  /** Shortcut for summary.scenario: null when showing the baseline. */
  scenario: ScenarioState | null;
  /** True during the first load and during a dataset-level refetch. */
  loading: boolean;
  /** True while /ask is running. */
  asking: boolean;
  /** True while /reset is running. */
  resetting: boolean;
  /** Load failure (for example no dataset loaded: code "no_dataset"). */
  error: api.ApiError | null;
  messages: ChatMessage[];
  askQuestion: (question: string) => Promise<void>;
  resetScenario: () => Promise<void>;
  refresh: () => Promise<void>;
}

const Ctx = createContext<ForecastState | null>(null);

function toApiError(err: unknown): api.ApiError {
  if (err instanceof api.ApiError) return err;
  return new api.ApiError(0, "unknown", err instanceof Error ? err.message : "Something went wrong.");
}

let nextId = 0;
const newId = () => `m${++nextId}`;

export function ForecastProvider({ children }: { children: React.ReactNode }) {
  const [days, setDaysState] = useState<Days>(30);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [forecast, setForecast] = useState<ForecastResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [asking, setAsking] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<api.ApiError | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const daysRef = useRef<Days>(30);
  const messagesRef = useRef<ChatMessage[]>([]);
  messagesRef.current = messages;

  const load = useCallback(async (d: Days) => {
    const [s, f] = await Promise.all([api.getSummary(), api.getForecast(d)]);
    setSummary(s);
    setForecast(f);
    setError(null);
  }, []);

  const refresh = useCallback(async () => {
    try {
      await load(daysRef.current);
    } catch (err) {
      setError(toApiError(err));
    } finally {
      setLoading(false);
    }
  }, [load]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const setDays = useCallback((d: Days) => {
    daysRef.current = d;
    setDaysState(d);
    // Keep the old series on screen until the new one arrives (no loading flash).
    api
      .getForecast(d)
      .then((f) => {
        if (daysRef.current === d) setForecast(f);
      })
      .catch((err) => setError(toApiError(err)));
  }, []);

  const askQuestion = useCallback(
    async (question: string) => {
      const text = question.trim();
      if (!text) return;
      const history: ChatTurn[] = messagesRef.current.map(({ role, content }) => ({ role, content }));
      setMessages((m) => [...m, { id: newId(), role: "user", content: text }]);
      setAsking(true);
      try {
        const response = await api.ask(text, history);
        await load(daysRef.current);
        setMessages((m) => [...m, { id: newId(), role: "assistant", content: response.answer, response }]);
      } catch (err) {
        setMessages((m) => [
          ...m,
          { id: newId(), role: "assistant", content: `That didn't work: ${toApiError(err).message}` },
        ]);
      } finally {
        setAsking(false);
      }
    },
    [load],
  );

  const resetScenario = useCallback(async () => {
    setResetting(true);
    try {
      await api.reset();
      setMessages([]);
      await load(daysRef.current);
    } catch (err) {
      setError(toApiError(err));
    } finally {
      setResetting(false);
    }
  }, [load]);

  const value = useMemo<ForecastState>(
    () => ({
      days,
      setDays,
      summary,
      forecast,
      scenario: summary?.scenario ?? null,
      loading,
      asking,
      resetting,
      error,
      messages,
      askQuestion,
      resetScenario,
      refresh,
    }),
    [days, setDays, summary, forecast, loading, asking, resetting, error, messages, askQuestion, resetScenario, refresh],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useForecast(): ForecastState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useForecast must be used inside <ForecastProvider>");
  return ctx;
}
