"use client";

import { money } from "@/lib/format";
import type { AccountType, UploadAccount } from "@/lib/types";

const options: { value: AccountType; label: string }[] = [
  { value: "operating", label: "Operating" },
  { value: "customer_funds", label: "Customer funds" },
];

const typeLabel: Record<AccountType, string> = {
  operating: "Operating",
  customer_funds: "Customer funds",
};

const th = "border-b border-line px-4 py-2.5 text-xs font-medium whitespace-nowrap text-muted";

export function AccountTagger({
  accounts,
  tags,
  disabled,
  onChange,
}: {
  accounts: UploadAccount[];
  tags: Record<string, AccountType>;
  disabled: boolean;
  onChange: (accountId: string, type: AccountType) => void;
}) {
  return (
    <div className="overflow-x-auto rounded-card border border-line">
      <table className="w-full border-collapse text-left text-sm">
        <caption className="sr-only">Which accounts are operating cash</caption>
        <thead>
          <tr className="bg-panel">
            <th scope="col" className={th}>
              Account
            </th>
            <th scope="col" className={`${th} text-right`}>
              Balance
            </th>
            <th scope="col" className={th}>
              Suggested
            </th>
            <th scope="col" className={th}>
              Type
            </th>
            <th scope="col" className={th}>
              In the forecast
            </th>
          </tr>
        </thead>
        <tbody>
          {accounts.map((account) => {
            const current = tags[account.account_id] ?? account.suggested_type;
            const counted = current === "operating";
            return (
              <tr key={account.account_id} className="border-b border-line last:border-b-0">
                <th scope="row" className="px-4 py-3 font-display text-base font-normal text-ink">
                  {account.account_name}
                </th>
                <td className="money px-4 py-3 text-right whitespace-nowrap text-ink">
                  {money(account.balance)}
                  <span className="ml-1.5 text-xs text-muted">{account.currency}</span>
                </td>
                <td className="px-4 py-3 whitespace-nowrap text-muted">{typeLabel[account.suggested_type]}</td>
                <td className="px-4 py-3">
                  <fieldset disabled={disabled}>
                    <legend className="sr-only">Account type for {account.account_name}</legend>
                    <div className="inline-flex rounded-full border border-line bg-panel p-0.5">
                      {options.map((opt) => {
                        const on = current === opt.value;
                        return (
                          <label
                            key={opt.value}
                            className={`cursor-pointer rounded-full px-3.5 py-1 text-sm font-medium whitespace-nowrap transition-colors duration-150 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink ${
                              on
                                ? opt.value === "operating"
                                  ? "bg-accent text-ink"
                                  : "bg-primary text-white"
                                : "text-muted hover:text-ink"
                            }`}
                          >
                            <input
                              type="radio"
                              name={`tag-${account.account_id}`}
                              value={opt.value}
                              checked={on}
                              onChange={() => onChange(account.account_id, opt.value)}
                              className="sr-only"
                            />
                            {opt.label}
                          </label>
                        );
                      })}
                    </div>
                  </fieldset>
                </td>
                <td className="px-4 py-3">
                  {counted ? (
                    <span className="inline-flex h-6 items-center gap-1.5 rounded-full bg-safe/15 px-2.5 text-xs font-medium whitespace-nowrap text-safe-ink">
                      <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-safe-ink" />
                      Counts toward runway
                    </span>
                  ) : (
                    <span className="inline-flex h-6 items-center rounded-full border border-dashed border-line px-2.5 text-xs font-medium whitespace-nowrap text-muted">
                      Not counted
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
