"use client";

import { AppNav } from "@/components/AppNav";
import { useForecast } from "@/lib/store";

export function TopBar() {
  const { summary, error } = useForecast();

  return (
    <AppNav
      context={summary ? { company: summary.company, asOf: summary.as_of } : null}
      pending={!summary && !error}
    />
  );
}
