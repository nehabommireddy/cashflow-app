import { money } from "@/lib/format";
import type { Account } from "@/lib/types";
import { Pill, SectionHeading } from "./parts";

export function AccountsStrip({ accounts }: { accounts: Account[] }) {
  return (
    <section>
      <SectionHeading lead="Accounts" rest="what counts as operating cash" />
      <ul className="mt-4 grid grid-cols-[repeat(auto-fit,minmax(280px,1fr))] gap-4">
        {accounts.map((account) => {
          const counted = account.type === "operating";
          return (
            <li
              key={account.account_id}
              className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-card border px-5 py-4 ${
                counted ? "border-line bg-white" : "border-dashed border-line bg-panel/60"
              }`}
            >
              <div className="min-w-0">
                <p className={`truncate text-sm ${counted ? "text-ink" : "text-muted"}`}>{account.account_name}</p>
                <p
                  className={`money mt-1 font-display text-2xl font-medium tracking-[-0.02em] ${
                    counted ? "text-ink" : "text-muted"
                  }`}
                >
                  {money(account.balance)}
                </p>
              </div>
              {counted ? (
                <Pill tone="safe">
                  <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-safe-ink" />
                  Counts toward runway
                </Pill>
              ) : (
                <Pill tone="quiet">Customer funds · not counted</Pill>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
