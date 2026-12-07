"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { useAsk } from "@/components/app-shell";
import {
  addTransaction,
  CategoryOption,
  deleteTransaction,
  editTransaction,
  getTransaction,
  listTransactions,
  TransactionDetail,
  TransactionEdit,
  TransactionFilters,
  TransactionItem,
  TransactionList,
} from "@/lib/api";
import { exactRupees, parseDay, rupees } from "@/lib/format";

// Every transaction, a month at a time (or a search across months), grouped by day. A row
// opens to show what the bank actually said, and the person can fix a name or category, add
// a note, exclude what doesn't belong, or add a cash spend. Every page reads the same data,
// so a change shows up on Home and in chat on their next load.

const SOURCE_LABELS: Record<string, string> = {
  sms: "Bank SMS",
  upi_notification: "UPI app notification",
  bank_statement: "Bank statement line",
  card_statement: "Card statement line",
};

const CHANNEL_LABELS: Record<string, string> = {
  upi: "UPI",
  card: "Card",
  neft: "NEFT",
  imps: "IMPS",
  nach: "Auto-debit (NACH)",
  bbps: "Bill payment (BBPS)",
  standing_instruction: "Standing instruction",
  card_charges: "Card charges",
  cash: "Cash",
  internal: "Between your accounts",
};

const monthLabel = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" });
const dayHeading = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short" });
const timeLabel = new Intl.DateTimeFormat("en-IN", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Kolkata",
});
const fullTime = new Intl.DateTimeFormat("en-IN", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZone: "Asia/Kolkata",
});

function todayIso(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function toPaise(text: string): number | null {
  const value = Number(text.replace(/[,₹\s]/g, ""));
  return Number.isFinite(value) && value > 0 ? Math.round(value * 100) : null;
}

function CategorySelect({
  categories,
  value,
  onChange,
  id,
  includeAll = false,
}: {
  categories: CategoryOption[];
  value: string;
  onChange: (value: string) => void;
  id?: string;
  includeAll?: boolean;
}) {
  const groups = useMemo(() => {
    const byGroup = new Map<string, CategoryOption[]>();
    for (const option of categories) {
      byGroup.set(option.group, [...(byGroup.get(option.group) ?? []), option]);
    }
    return [...byGroup.entries()];
  }, [categories]);
  return (
    <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
      {includeAll ? <option value="">All categories</option> : null}
      {groups.map(([group, options]) => (
        <optgroup key={group} label={group}>
          {options.map((option) => (
            <option key={option.key} value={option.key}>
              {option.label}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

// ---- add a transaction

function AddForm({
  categories,
  accounts,
  onDone,
  onCancel,
}: {
  categories: CategoryOption[];
  accounts: TransactionList["accounts"];
  onDone: () => void;
  onCancel: () => void;
}) {
  const [direction, setDirection] = useState<"out" | "in">("out");
  const [amount, setAmount] = useState("");
  const [name, setName] = useState("");
  const [category, setCategory] = useState("dining_out");
  const [day, setDay] = useState(todayIso());
  const [accountId, setAccountId] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const paise = toPaise(amount);
    if (!paise) return setError("Enter an amount in rupees.");
    if (!name.trim()) return setError("Say what it was for.");
    setSaving(true);
    setError(null);
    try {
      await addTransaction({
        direction,
        amount_paise: paise,
        name: name.trim(),
        category,
        day,
        account_id: accountId || null,
        note: note.trim() || null,
      });
      onDone();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't save it.");
      setSaving(false);
    }
  }

  return (
    <form className="widget txn-form" onSubmit={submit}>
      <header className="widget-head">
        <h2>Add a transaction</h2>
      </header>
      <p className="widget-note form-intro">
        For cash and anything your bank doesn&apos;t show. It counts in your spending and
        budget, but doesn&apos;t change a balance: balances come from your bank.
      </p>
      <div className="segmented" role="radiogroup" aria-label="Money out or in">
        {(["out", "in"] as const).map((value) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={direction === value}
            className={direction === value ? "active" : ""}
            onClick={() => setDirection(value)}
          >
            {value === "out" ? "Money out" : "Money in"}
          </button>
        ))}
      </div>
      <div className="form-grid">
        <label>
          Amount (₹)
          <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="250" autoFocus />
        </label>
        <label>
          What for
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Chai and samosa" />
        </label>
        <label>
          Category
          <CategorySelect categories={categories} value={category} onChange={setCategory} />
        </label>
        <label>
          Date
          <input type="date" value={day} max={todayIso()} onChange={(e) => setDay(e.target.value)} />
        </label>
        <label>
          Paid from
          <select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
            <option value="">Cash</option>
            {accounts
              .filter((account) => account.name !== "Cash")
              .map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name}
                </option>
              ))}
          </select>
        </label>
        <label className="span-2">
          Note (optional)
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
        </label>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="form-actions">
        <button type="submit" className="button-primary" disabled={saving}>
          {saving ? "Saving…" : "Add"}
        </button>
        <button type="button" className="button-quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

// ---- one transaction, opened

function EditForm({
  detail,
  categories,
  onSaved,
  onCancel,
}: {
  detail: TransactionDetail;
  categories: CategoryOption[];
  onSaved: (detail: TransactionDetail) => void;
  onCancel: () => void;
}) {
  const manual = detail.origin === "manual";
  const [name, setName] = useState(detail.name);
  const [category, setCategory] = useState(detail.category);
  const [always, setAlways] = useState(false);
  const [note, setNote] = useState(detail.note ?? "");
  const [amount, setAmount] = useState(String(Math.abs(detail.amount_paise) / 100));
  const [direction, setDirection] = useState<"out" | "in">(detail.amount_paise > 0 ? "in" : "out");
  const [day, setDay] = useState(detail.day);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const edit: TransactionEdit = {};
    if (name.trim() && name.trim() !== detail.name) edit.name = name.trim();
    if (category !== detail.category || always) {
      edit.category = category;
      edit.apply_to_merchant = always;
    }
    if (note.trim() !== (detail.note ?? "")) edit.note = note.trim();
    if (manual) {
      const paise = toPaise(amount);
      if (!paise) return setError("Enter an amount in rupees.");
      if (paise !== Math.abs(detail.amount_paise)) edit.amount_paise = paise;
      if ((detail.amount_paise > 0 ? "in" : "out") !== direction) edit.direction = direction;
      if (day !== detail.day) edit.day = day;
    }
    if (Object.keys(edit).length === 0) return onCancel();
    setSaving(true);
    setError(null);
    try {
      onSaved(await editTransaction(detail.id, edit));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't save the change.");
      setSaving(false);
    }
  }

  return (
    <form className="txn-edit" onSubmit={submit}>
      <div className="form-grid">
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
        </label>
        <label>
          Category
          <CategorySelect categories={categories} value={category} onChange={setCategory} />
        </label>
        {manual ? (
          <>
            <label>
              Amount (₹)
              <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </label>
            <label>
              Money
              <select value={direction} onChange={(e) => setDirection(e.target.value as "out" | "in")}>
                <option value="out">Out</option>
                <option value="in">In</option>
              </select>
            </label>
            <label>
              Date
              <input type="date" value={day} max={todayIso()} onChange={(e) => setDay(e.target.value)} />
            </label>
          </>
        ) : null}
        <label className="span-2">
          Note
          <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} placeholder="Anything to remember about it" />
        </label>
      </div>
      {detail.merchant ? (
        <label className="check-row">
          <input type="checkbox" checked={always} onChange={(e) => setAlways(e.target.checked)} />
          Always put {detail.name} in this category, including past transactions
        </label>
      ) : null}
      {!manual ? (
        <p className="widget-note">Amount and date come from your bank. If this is wrong, exclude it.</p>
      ) : null}
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="form-actions">
        <button type="submit" className="button-primary" disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
        <button type="button" className="button-quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Detail({
  item,
  categories,
  onChanged,
  onDeleted,
}: {
  item: TransactionItem;
  categories: CategoryOption[];
  onChanged: () => void;
  onDeleted: () => void;
}) {
  const ask = useAsk();
  const [detail, setDetail] = useState<TransactionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getTransaction(item.id)
      .then((value) => !cancelled && setDetail(value))
      .catch((caught) => !cancelled && setError(caught instanceof Error ? caught.message : "Couldn't load it."));
    return () => {
      cancelled = true;
    };
  }, [item.id, item.edited, item.excluded, item.category, item.name, item.note, item.amount_paise]);

  async function toggleExcluded() {
    if (!detail) return;
    setBusy(true);
    try {
      setDetail(await editTransaction(detail.id, { excluded: !detail.excluded }));
      onChanged();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't change it.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!detail || !window.confirm(`Delete “${detail.name}”? This can't be undone.`)) return;
    setBusy(true);
    try {
      await deleteTransaction(detail.id);
      onDeleted();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't delete it.");
      setBusy(false);
    }
  }

  if (error) return <div className="txn-detail"><p className="form-error">{error}</p></div>;
  if (!detail) return <div className="txn-detail"><p className="widget-note">Loading…</p></div>;

  const facts: [string, string | null][] = [
    ["When", fullTime.format(new Date(detail.occurred_at))],
    ["Account", detail.account_name],
    ["How", detail.channel ? (CHANNEL_LABELS[detail.channel] ?? detail.channel) : null],
    [detail.amount_paise < 0 ? "Paid to" : "From", detail.counterparty],
    ["Reference", detail.reference],
    ["Category", detail.category_label],
  ];

  return (
    <div className="txn-detail">
      {editing ? (
        <EditForm
          detail={detail}
          categories={categories}
          onSaved={(saved) => {
            setDetail(saved);
            setEditing(false);
            onChanged();
          }}
          onCancel={() => setEditing(false)}
        />
      ) : (
        <>
          <dl className="txn-facts">
            {facts
              .filter(([, value]) => value)
              .map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
          </dl>
          {detail.note ? <p className="txn-note">“{detail.note}”</p> : null}
          {detail.rule_category && detail.merchant ? (
            <p className="widget-note">
              {detail.name} always goes in{" "}
              {categories.find((c) => c.key === detail.rule_category)?.label ?? detail.rule_category}.
            </p>
          ) : null}

          <h3 className="widget-sub">Where this came from</h3>
          {detail.origin === "manual" ? (
            <p className="widget-note">You added this yourself.</p>
          ) : detail.sources.length === 0 ? (
            <p className="widget-note">{detail.description_raw}</p>
          ) : (
            <ul className="source-list">
              {detail.sources.map((source, index) => (
                <li key={index}>
                  <span className="source-head">
                    {SOURCE_LABELS[source.kind] ?? source.kind}
                    {source.sender ? ` · ${source.sender}` : ""}
                    <time>{fullTime.format(new Date(source.received_at))}</time>
                  </span>
                  <pre>{source.raw_text}</pre>
                </li>
              ))}
            </ul>
          )}

          <div className="form-actions">
            <button type="button" className="button-quiet" onClick={() => setEditing(true)} disabled={busy}>
              Edit
            </button>
            {detail.origin === "manual" ? (
              <button type="button" className="button-quiet danger" onClick={remove} disabled={busy}>
                Delete
              </button>
            ) : (
              <button type="button" className="button-quiet" onClick={toggleExcluded} disabled={busy}>
                {detail.excluded ? "Include again" : "Exclude"}
              </button>
            )}
            <button
              type="button"
              className="button-quiet ask"
              onClick={() =>
                ask(
                  `Tell me about the ${exactRupees(Math.abs(detail.amount_paise))} ${
                    detail.amount_paise < 0 ? "payment to" : "money from"
                  } ${detail.name} on ${dayHeading.format(parseDay(detail.day))}.`,
                )
              }
            >
              Ask Vitta about this →
            </button>
          </div>
          {!detail.excluded && detail.origin === "imported" ? (
            <p className="widget-note small">
              Exclude a duplicate, a move between your own accounts, or anything that
              isn&apos;t really yours. It stays here but leaves every figure.
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}

// ---- the page

type Loaded = { data: TransactionList } | { error: string } | null;

export function TransactionsPage() {
  const [filters, setFilters] = useState<TransactionFilters>({});
  const [search, setSearch] = useState("");
  const [loaded, setLoaded] = useState<Loaded>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [version, setVersion] = useState(0);

  // Search as you type, a moment after the last key.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setFilters((current) =>
        (current.q ?? "") === search.trim()
          ? current
          : { ...current, q: search.trim(), month: search.trim() ? null : current.month },
      );
    }, 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let cancelled = false;
    listTransactions(filters)
      .then((data) => !cancelled && setLoaded({ data }))
      .catch(
        (caught) =>
          !cancelled &&
          setLoaded({ error: caught instanceof Error ? caught.message : "Couldn't load transactions." }),
      );
    return () => {
      cancelled = true;
    };
  }, [filters, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  const data = loaded && "data" in loaded ? loaded.data : null;
  const monthValue = filters.month ?? data?.month ?? "";
  const monthIndex = data ? data.months.indexOf(monthValue) : -1;
  const setFilter = (patch: Partial<TransactionFilters>) => {
    setOpen(null);
    setFilters((current) => ({ ...current, ...patch }));
  };
  const goToMonth = (month: string | null) => {
    if (month) setSearch(""); // picking a month leaves the search
    setFilter(month ? { month, q: "" } : { month: null });
  };

  return (
    <main className="page transactions">
      <header className="page-head">
        <div>
          <p className="eyebrow">Transactions</p>
          <h1>{data?.month ? monthLabel.format(parseDay(data.month)) : data ? "Every month" : "Transactions"}</h1>
        </div>
        {!adding ? (
          <button type="button" className="button-primary" onClick={() => setAdding(true)}>
            + Add a transaction
          </button>
        ) : null}
      </header>

      {adding && data ? (
        <AddForm
          categories={data.categories}
          accounts={data.accounts}
          onDone={() => {
            setAdding(false);
            reload();
          }}
          onCancel={() => setAdding(false)}
        />
      ) : null}

      <div className="txn-toolbar">
        <div className="month-stepper">
          <button
            type="button"
            aria-label="Earlier month"
            disabled={!data || monthIndex < 0 || monthIndex >= data.months.length - 1}
            onClick={() => data && goToMonth(data.months[monthIndex + 1])}
          >
            ‹
          </button>
          <select
            aria-label="Month"
            value={monthValue || "all"}
            onChange={(e) => goToMonth(e.target.value === "all" ? null : e.target.value)}
          >
            {filters.q ? <option value="all">All months</option> : null}
            {(data?.months ?? []).map((month) => (
              <option key={month} value={month}>
                {monthLabel.format(parseDay(month))}
              </option>
            ))}
          </select>
          <button
            type="button"
            aria-label="Later month"
            disabled={!data || monthIndex <= 0}
            onClick={() => data && goToMonth(data.months[monthIndex - 1])}
          >
            ›
          </button>
        </div>
        <input
          type="search"
          className="txn-search"
          placeholder="Search every month: Swiggy, rent, a UPI ID…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search transactions"
        />
        {data ? (
          <CategorySelect
            categories={data.categories}
            value={filters.category ?? ""}
            onChange={(value) => setFilter({ category: value })}
            includeAll
          />
        ) : null}
        <select
          aria-label="Account"
          value={filters.account_id ?? ""}
          onChange={(e) => setFilter({ account_id: e.target.value })}
        >
          <option value="">All accounts</option>
          {(data?.accounts ?? []).map((account) => (
            <option key={account.id} value={account.id}>
              {account.name}
            </option>
          ))}
        </select>
        <div className="segmented" role="radiogroup" aria-label="Direction">
          {([
            ["", "All"],
            ["out", "Out"],
            ["in", "In"],
          ] as const).map(([value, label]) => (
            <button
              key={label}
              type="button"
              role="radio"
              aria-checked={(filters.direction ?? "") === value}
              className={(filters.direction ?? "") === value ? "active" : ""}
              onClick={() => setFilter({ direction: value })}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {loaded === null ? (
        <div className="widget skeleton" aria-busy="true" />
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : (
        <>
          <dl className="txn-totals">
            <div>
              <dt>Money out</dt>
              <dd>{rupees(loaded.data.totals.out_paise)}</dd>
            </div>
            <div>
              <dt>Money in</dt>
              <dd>{rupees(loaded.data.totals.in_paise)}</dd>
            </div>
            <div>
              <dt>Transactions</dt>
              <dd>{loaded.data.totals.count}</dd>
            </div>
            {loaded.data.totals.excluded_count > 0 || loaded.data.totals.moves_count > 0 ? (
              <p className="txn-excluded-note">
                {[
                  loaded.data.totals.moves_count > 0
                    ? `Card bill payments move money between your own accounts, so they're listed but not counted`
                    : null,
                  loaded.data.totals.excluded_count > 0
                    ? `${loaded.data.totals.excluded_count} excluded, not counted`
                    : null,
                ]
                  .filter(Boolean)
                  .join(". ")}
                .
              </p>
            ) : null}
          </dl>
          {loaded.data.truncated ? (
            <p className="widget-note">Showing the latest 500 matches. Narrow the search to see older ones.</p>
          ) : null}

          {loaded.data.days.length === 0 ? (
            <div className="widget widget-empty">
              <p>Nothing here.</p>
              <span>
                {filters.q || filters.category || filters.account_id || filters.direction
                  ? "Try a different search or filter."
                  : "No transactions this month yet."}
              </span>
            </div>
          ) : (
            <div className="txn-days">
              {loaded.data.days.map((group) => (
                <section key={group.day} className="txn-day">
                  <header>
                    <h2>{dayHeading.format(parseDay(group.day))}</h2>
                    <span>
                      {group.out_paise > 0 ? `${exactRupees(group.out_paise)} out` : null}
                      {group.out_paise > 0 && group.in_paise > 0 ? " · " : null}
                      {group.in_paise > 0 ? `${exactRupees(group.in_paise)} in` : null}
                    </span>
                  </header>
                  <ul>
                    {group.items.map((item) => (
                      <li key={item.id} className={`${item.excluded ? "excluded" : ""} ${open === item.id ? "open" : ""}`}>
                        <button
                          type="button"
                          className="txn-row"
                          aria-expanded={open === item.id}
                          onClick={() => setOpen(open === item.id ? null : item.id)}
                        >
                          <span className="item-name">
                            <span className="txn-name">
                              {item.name}
                              {item.origin === "manual" ? <span className="txn-tag">Added by you</span> : null}
                              {item.excluded ? <span className="txn-tag">Excluded</span> : null}
                              {item.edited && item.origin !== "manual" && !item.excluded ? (
                                <span className="txn-tag">Edited</span>
                              ) : null}
                            </span>
                            <small>
                              {item.category_label} · {item.account_name} · {timeLabel.format(new Date(item.occurred_at))}
                            </small>
                          </span>
                          <span className={`item-amount ${item.amount_paise > 0 ? "money-in" : ""}`}>
                            {item.amount_paise > 0 ? "+" : ""}
                            {exactRupees(Math.abs(item.amount_paise))}
                          </span>
                        </button>
                        {open === item.id ? (
                          <Detail
                            item={item}
                            categories={loaded.data.categories}
                            onChanged={reload}
                            onDeleted={() => {
                              setOpen(null);
                              reload();
                            }}
                          />
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </>
      )}
    </main>
  );
}
