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
    <section aria-labelledby="tagging-title" className="rounded-card border border-line bg-page p-6">
      <h4 id="tagging-title" className="font-display text-xl text-ink">
        Which accounts are operating cash?
      </h4>
      <p className="mt-2 text-sm text-muted">
        Only operating accounts feed the forecast. Customer funds are never counted.
      </p>

      <ul className="mt-5 divide-y divide-line border-y border-line">
        {accounts.map((account) => {
          const current = tags[account.account_id] ?? account.suggested_type;
          return (
            <li key={account.account_id} className="flex items-center gap-6 py-4">
              <div className="min-w-0 flex-1">
                <p className="truncate font-display text-base text-ink">{account.account_name}</p>
                <p className="mt-0.5 text-sm text-muted">
                  {current === "operating" ? "Feeds the forecast" : "Not counted"}
                  <span aria-hidden> · </span>
                  Suggested: {typeLabel[account.suggested_type]}
                </p>
              </div>

              <p className="money text-right text-base text-ink">
                {money(account.balance)}
                <span className="ml-1.5 text-xs text-muted">{account.currency}</span>
              </p>

              <fieldset disabled={disabled} className="shrink-0">
                <legend className="sr-only">Account type for {account.account_name}</legend>
                <div className="flex rounded-full border border-line bg-panel p-1">
                  {options.map((opt) => {
                    const on = current === opt.value;
                    return (
                      <label
                        key={opt.value}
                        className={`cursor-pointer rounded-full px-4 py-1.5 text-sm font-medium transition-colors duration-150 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink ${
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
            </li>
          );
        })}
      </ul>
    </section>
  );
}
