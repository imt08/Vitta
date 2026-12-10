"use client";

import Link from "next/link";
import { FormEvent, ReactNode, useEffect, useMemo, useState } from "react";

import { useAsk } from "@/components/app-shell";
import { Meter } from "@/components/charts";
import { goalStatus, Status, Tone } from "@/components/status";
import {
  addPlanGoal,
  editPlanGoal,
  getPlan,
  GoalInput,
  GoalProgress,
  Plan,
  resetPlanBudget,
  savePlanBudget,
  savePlanSavingsTarget,
} from "@/lib/api";
import { parseDay, rupees } from "@/lib/format";

// Plan: where savings go next, the savings target, the budget, goals and protection, all
// editable here. Every change goes through the same functions the chat uses, so "set my food
// budget to ₹8,000" in chat and the same edit here are one and the same. Each save returns the
// whole plan, so a change's knock-on effects (the budget's room, the next step) show at once.

type Loaded = { plan: Plan } | { error: string } | null;
type Save = (action: () => Promise<Plan>) => Promise<boolean>;

const monthYear = new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" });

function toPaise(text: string): number | null {
  const digits = text.replace(/[^\d.]/g, "");
  if (!digits) return null;
  const value = Number(digits);
  return Number.isFinite(value) ? Math.round(value * 100) : null;
}

function asRupees(paise: number | null | undefined): string {
  return paise === null || paise === undefined ? "" : String(Math.round(paise / 100));
}

function RupeeInput({
  value,
  onChange,
  label,
  placeholder,
}: {
  value: string;
  onChange: (value: string) => void;
  label: string;
  placeholder?: string;
}) {
  return (
    <span className="rupee-input">
      <span aria-hidden="true">₹</span>
      <input
        inputMode="numeric"
        aria-label={label}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value.replace(/[^\d]/g, ""))}
      />
    </span>
  );
}

function Section({
  title,
  ask,
  className = "",
  aside,
  children,
}: {
  title: string;
  ask?: string;
  className?: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  const askVitta = useAsk();
  return (
    <section className={`widget ${className}`}>
      <header className="widget-head">
        <h2>{title}</h2>
        {aside}
      </header>
      <div className="widget-body">{children}</div>
      {ask ? (
        <button type="button" className="widget-ask" onClick={() => askVitta(ask)}>
          {ask} <span aria-hidden="true">→</span>
        </button>
      ) : null}
    </section>
  );
}

// ---- where savings go next

const STEP_STATUS: Record<Plan["priorities"]["steps"][number]["status"], [Tone, string]> = {
  done: ["good", "In place"],
  now: ["warning", "Next"],
  later: ["neutral", "Later"],
  check: ["warning", "Worth checking"],
};

function Priorities({ plan }: { plan: Plan }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section
      title="Where your savings go next"
      ask="Why is this my next step, and how do I do it?"
      className="w-full"
      aside={<span className="widget-stat">in order: each step makes the next one safer</span>}
    >
      <ol className="ladder">
        {plan.priorities.steps.map((step, index) => {
          const [tone, label] = STEP_STATUS[step.status];
          return (
            <li key={step.key} className={`ladder-step ${step.status}`}>
              <span className="ladder-index" aria-hidden="true">
                {index + 1}
              </span>
              <div className="ladder-body">
                <div className="ladder-head">
                  <h3>{step.title}</h3>
                  <Status tone={tone} label={label} />
                </div>
                <p>{step.summary}</p>
                <button
                  type="button"
                  className="link-button"
                  aria-expanded={open === step.key}
                  onClick={() => setOpen(open === step.key ? null : step.key)}
                >
                  {open === step.key ? "Hide why" : "Why here?"}
                </button>
                {open === step.key ? <p className="ladder-why">{step.why}</p> : null}
              </div>
            </li>
          );
        })}
      </ol>
      <p className="chart-foot">Categories only: Vitta never picks a specific fund, stock or policy.</p>
    </Section>
  );
}

// ---- savings target

function SavingsTarget({ plan, save }: { plan: Plan; save: Save }) {
  const { savings } = plan;
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(asRupees(savings.monthly_target_paise));
  const suggested = savings.target_source === "suggested";

  async function submit(event: FormEvent) {
    event.preventDefault();
    const paise = toPaise(value);
    if (paise === null) return;
    if (await save(() => savePlanSavingsTarget(paise))) setEditing(false);
  }

  return (
    <Section title="Monthly savings target" ask="How much should I be saving each month?" className="w-third">
      <p className="tile-value">{rupees(savings.monthly_target_paise)}</p>
      <p className="widget-note">
        {suggested
          ? "Vitta's suggestion: 20% of your usual income. Set your own any time."
          : "The target you set."}
      </p>
      <div className="meter-block plan-meter">
        <span className="meter-head">
          <span>Saved this month</span>
          <span className="meter-value">
            {rupees(savings.saved_this_month_paise)}
            <small> / {rupees(savings.monthly_target_paise)}</small>
          </span>
        </span>
        <Meter value={savings.saved_this_month_paise} total={savings.monthly_target_paise} />
        <small className="meter-caption">
          Usually {rupees(savings.typical_monthly_saving_paise)} a month
          {savings.goals_need_per_month_paise
            ? ` · goals need ${rupees(savings.goals_need_per_month_paise)}`
            : ""}
        </small>
      </div>
      {savings.goals_need_per_month_paise > 0 && !savings.target_covers_goals ? (
        <p className="widget-note">
          <Status tone="warning" label="Below what your goals need" />
        </p>
      ) : null}
      {editing ? (
        <form className="inline-form" onSubmit={submit}>
          <RupeeInput value={value} onChange={setValue} label="Monthly savings target in rupees" />
          <button type="submit" className="button-primary">
            Save
          </button>
          <button type="button" className="button-quiet" onClick={() => setEditing(false)}>
            Cancel
          </button>
        </form>
      ) : (
        <div className="form-actions">
          <button type="button" className="button-quiet" onClick={() => setEditing(true)}>
            {suggested ? "Set my own target" : "Change"}
          </button>
          {!suggested ? (
            <button type="button" className="button-quiet" onClick={() => save(() => savePlanSavingsTarget(null))}>
              Use Vitta&apos;s suggestion
            </button>
          ) : null}
        </div>
      )}
    </Section>
  );
}

// ---- budget

function Budget({ plan, save }: { plan: Plan; save: Save }) {
  const { budget } = plan;
  const initial = useMemo(
    () => Object.fromEntries(budget.lines.map((line) => [line.envelope, asRupees(line.budget_paise)])),
    [budget.lines],
  );
  const [values, setValues] = useState<Record<string, string>>(initial);

  const total = budget.lines.reduce((sum, line) => sum + (toPaise(values[line.envelope] ?? "") ?? 0), 0);
  const changed = budget.lines.filter(
    (line) => (toPaise(values[line.envelope] ?? "") ?? 0) !== line.budget_paise,
  );
  const overRoom = budget.room_for_flexible_paise > 0 && total > budget.room_for_flexible_paise;
  const proposed = budget.status === "proposed";

  return (
    <Section
      title={proposed ? "Suggested budget" : "Your budget"}
      ask="Is my budget realistic?"
      className="w-wide"
      aside={<span className="widget-stat">{budget.month} · {budget.days_left_in_month} days left</span>}
    >
      <dl className="room-row">
        <div>
          <dt>Usual income</dt>
          <dd>{rupees(budget.typical_income_paise)}</dd>
        </div>
        <div>
          <dt>Fixed costs</dt>
          <dd>−{rupees(budget.typical_fixed_costs_paise)}</dd>
        </div>
        <div>
          <dt>Set aside to save</dt>
          <dd>−{rupees(budget.savings_set_aside_paise)}</dd>
        </div>
        <div className="room-total">
          <dt>Room for everyday spending</dt>
          <dd>{rupees(budget.room_for_flexible_paise)}</dd>
        </div>
      </dl>
      <table className="budget-table">
        <thead>
          <tr>
            <th scope="col">Category</th>
            <th scope="col">Usually</th>
            <th scope="col">This month</th>
            <th scope="col">Budget</th>
          </tr>
        </thead>
        <tbody>
          {budget.lines.map((line) => (
            <tr key={line.envelope}>
              <th scope="row">
                {line.label}
                {!proposed && line.status === "watch" ? <Status tone="warning" label="Watch" /> : null}
                {!proposed && line.status === "over" ? <Status tone="critical" label="Over" /> : null}
              </th>
              <td>{rupees(line.typical_month_paise)}</td>
              <td>{rupees(line.spent_this_month_paise)}</td>
              <td>
                <RupeeInput
                  label={`${line.label} budget in rupees`}
                  value={values[line.envelope] ?? ""}
                  onChange={(value) => setValues((current) => ({ ...current, [line.envelope]: value }))}
                />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            <td>{rupees(budget.lines.reduce((sum, line) => sum + line.typical_month_paise, 0))}</td>
            <td>{rupees(budget.lines.reduce((sum, line) => sum + line.spent_this_month_paise, 0))}</td>
            <td className={overRoom ? "over-room" : ""}>{rupees(total)}</td>
          </tr>
        </tfoot>
      </table>
      {overRoom ? (
        <p className="widget-note">
          <Status tone="warning" label={`${rupees(total - budget.room_for_flexible_paise)} more than the room`} /> It
          would come out of what you set aside to save.
        </p>
      ) : null}
      {[...budget.warnings, ...budget.notes].map((line) => (
        <p key={line} className="widget-note">
          {line}
        </p>
      ))}
      <div className="form-actions">
        {proposed ? (
          <button
            type="button"
            className="button-primary"
            onClick={() =>
              save(() =>
                savePlanBudget(
                  changed.map((line) => ({ envelope: line.envelope, amount_paise: toPaise(values[line.envelope] ?? "") ?? 0 })),
                ),
              )
            }
          >
            {changed.length ? "Save this budget" : "Use this budget"}
          </button>
        ) : (
          <button
            type="button"
            className="button-primary"
            disabled={!changed.length}
            onClick={() =>
              save(() =>
                savePlanBudget(
                  changed.map((line) => ({ envelope: line.envelope, amount_paise: toPaise(values[line.envelope] ?? "") ?? 0 })),
                ),
              )
            }
          >
            Save changes
          </button>
        )}
        {changed.length ? (
          <button type="button" className="button-quiet" onClick={() => setValues(initial)}>
            Undo edits
          </button>
        ) : null}
        {!proposed ? (
          <button type="button" className="button-quiet" onClick={() => save(resetPlanBudget)}>
            Go back to Vitta&apos;s suggestion
          </button>
        ) : null}
      </div>
      <p className="chart-foot">
        Covers everyday spending only. Rent, bills, EMIs, insurance and saving sit outside it.
      </p>
    </Section>
  );
}

// ---- goals

function GoalForm({
  goal,
  onSubmit,
  onCancel,
}: {
  goal?: GoalProgress;
  onSubmit: (input: GoalInput & { description: string }) => Promise<boolean>;
  onCancel: () => void;
}) {
  const [name, setName] = useState(goal?.description ?? "");
  const [target, setTarget] = useState(asRupees(goal?.target_amount_paise));
  const [by, setBy] = useState(goal?.target_date?.slice(0, 7) ?? "");
  const [saved, setSaved] = useState(asRupees(goal?.saved_paise));
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (name.trim().length < 2) return setError("Give the goal a name.");
    const input: GoalInput & { description: string } = { description: name.trim() };
    const targetPaise = toPaise(target);
    if (targetPaise) input.target_paise = targetPaise;
    if (by) input.target_date = `${by}-01`;
    else if (goal?.target_date) input.clear_target_date = true;
    const savedPaise = toPaise(saved);
    if (savedPaise !== null && savedPaise !== goal?.saved_paise) input.saved_paise = savedPaise;
    setError(null);
    await onSubmit(input);
  }

  return (
    <form className="goal-form" onSubmit={submit}>
      <div className="form-grid">
        <label>
          What for
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} placeholder="Emergency fund, a bike, a trip…" autoFocus />
        </label>
        <label>
          Amount
          <RupeeInput label="Goal amount in rupees" value={target} onChange={setTarget} placeholder="1,00,000" />
        </label>
        <label>
          By (optional)
          <input type="month" value={by} onChange={(e) => setBy(e.target.value)} />
        </label>
        <label>
          Saved so far
          <RupeeInput label="Saved so far in rupees" value={saved} onChange={setSaved} placeholder="0" />
        </label>
      </div>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="form-actions">
        <button type="submit" className="button-primary">
          {goal ? "Save" : "Add goal"}
        </button>
        <button type="button" className="button-quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Goals({ plan, save }: { plan: Plan; save: Save }) {
  const [editing, setEditing] = useState<string | null>(null); // a goal id, or "new"
  return (
    <Section title="Goals" ask="Am I on track for my goals?" className="w-half">
      {plan.goals.length === 0 && editing !== "new" ? (
        <div className="widget-empty">
          <p>No goals yet.</p>
          <span>Add one here, or tell Vitta what you&apos;re saving for.</span>
        </div>
      ) : null}
      <ul className="meter-list">
        {plan.goals.map((goal) => {
          const [tone, label] = goalStatus(goal.status);
          return (
            <li key={goal.goal_id}>
              {editing === goal.goal_id ? (
                <GoalForm
                  goal={goal}
                  onSubmit={async (input) => {
                    const ok = await save(() => editPlanGoal(goal.goal_id, input));
                    if (ok) setEditing(null);
                    return ok;
                  }}
                  onCancel={() => setEditing(null)}
                />
              ) : (
                <>
                  <span className="meter-head">
                    <span>{goal.description}</span>
                    <span className="meter-value">
                      {rupees(goal.saved_paise)}
                      {goal.target_amount_paise ? <small> / {rupees(goal.target_amount_paise)}</small> : null}
                    </span>
                  </span>
                  <Meter value={goal.saved_paise} total={goal.target_amount_paise ?? 0} />
                  <small className="meter-caption">
                    <Status tone={tone} label={label} />
                    {goal.needed_per_month_paise && goal.status !== "done"
                      ? ` needs ${rupees(goal.needed_per_month_paise)} a month`
                      : ""}
                    {goal.target_date ? ` by ${monthYear.format(parseDay(goal.target_date))}` : ""}
                    {` · recently ${rupees(goal.recent_monthly_paise)} a month`}
                  </small>
                  <div className="goal-actions">
                    <button type="button" className="link-button" onClick={() => setEditing(goal.goal_id)}>
                      Edit
                    </button>
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => save(() => editPlanGoal(goal.goal_id, { status: "completed" }))}
                    >
                      Mark reached
                    </button>
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => save(() => editPlanGoal(goal.goal_id, { status: "abandoned" }))}
                    >
                      Set aside
                    </button>
                  </div>
                </>
              )}
            </li>
          );
        })}
      </ul>
      {editing === "new" ? (
        <GoalForm
          onSubmit={async (input) => {
            const ok = await save(() => addPlanGoal(input));
            if (ok) setEditing(null);
            return ok;
          }}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <div className="form-actions">
          <button type="button" className="button-quiet" onClick={() => setEditing("new")}>
            + Add a goal
          </button>
        </div>
      )}
      <p className="chart-foot">
        Transfers into savings whose description mentions a goal&apos;s name count towards it.
      </p>
      {plan.finished_goals.length ? (
        <details className="table-view">
          <summary>Reached or set aside ({plan.finished_goals.length})</summary>
          <ul className="item-list finished-goals">
            {plan.finished_goals.map((goal) => (
              <li key={goal.goal_id}>
                <span className="item-name">
                  {goal.description}
                  <small>{rupees(goal.saved_paise)} saved</small>
                </span>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => save(() => editPlanGoal(goal.goal_id, { status: "active" }))}
                >
                  Bring back
                </button>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </Section>
  );
}

// ---- protection

const POLICY_KIND: Record<string, string> = {
  term_life: "Term life",
  health: "Health",
  personal_accident: "Personal accident",
  critical_illness: "Critical illness",
  motor: "Motor",
  home: "Home",
  endowment: "Endowment",
  money_back: "Money-back",
  ulip: "ULIP",
};

const FREQUENCY: Record<string, string> = {
  monthly: "a month",
  quarterly: "a quarter",
  half_yearly: "every six months",
  yearly: "a year",
  single: "once",
};

function Protection({ plan }: { plan: Plan }) {
  const { protection } = plan;
  const met = protection.assessment.met;
  const [tone, label]: [Tone, string] =
    met === true ? ["good", "Covered"] : met === false ? ["warning", "Gaps"] : ["neutral", "Not known"];
  return (
    <Section
      title="Protection"
      ask="Is my insurance enough for my situation?"
      className="w-half"
      aside={
        <span className="head-aside">
          <Status tone={tone} label={label} />
          <Link href="/wealth#protection" className="widget-link">
            Details
          </Link>
        </span>
      }
    >
      {protection.status === "missing" ? (
        <div className="widget-empty">
          <p>Vitta doesn&apos;t know your policies yet.</p>
          {protection.unlock ? <span>{protection.unlock}.</span> : null}
        </div>
      ) : (
        <>
          <p className="widget-note strong">{protection.assessment.summary}</p>
          <ul className="item-list policy-list">
            {protection.policies.map((policy) => (
              <li key={policy.id}>
                <span className="item-name">
                  {POLICY_KIND[policy.kind] ?? policy.kind} · {policy.insurer}
                  <small>
                    {policy.covers.length ? `Covers ${policy.covers.join(", ")}` : "Covers you"}
                    {policy.premium_paise
                      ? ` · ${rupees(policy.premium_paise)} ${FREQUENCY[policy.premium_frequency ?? ""] ?? ""}`
                      : ""}
                    {policy.employer_provided ? " · from your employer" : ""}
                    {policy.renewal_date ? ` · renews ${monthYear.format(parseDay(policy.renewal_date))}` : ""}
                  </small>
                  {policy.nominee_set === false ? <Status tone="warning" label="No nominee" /> : null}
                </span>
                <span className="item-amount">{rupees(policy.cover_paise)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Section>
  );
}

// ---- page

export function PlanPage() {
  const [loaded, setLoaded] = useState<Loaded>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getPlan()
      .then((plan) => !cancelled && setLoaded({ plan }))
      .catch(
        (caught) => !cancelled && setLoaded({ error: caught instanceof Error ? caught.message : "Couldn't load your plan." }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  const save: Save = async (action) => {
    setSaving(true);
    setError(null);
    try {
      setLoaded({ plan: await action() });
      return true;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Couldn't save that.");
      return false;
    } finally {
      setSaving(false);
    }
  };

  const plan = loaded && "plan" in loaded ? loaded.plan : null;

  return (
    <main className="page plan" aria-busy={saving}>
      <header className="page-head">
        <div>
          <p className="eyebrow">Plan</p>
          <h1>{plan ? `Your plan for ${plan.budget.month.split(" ")[0]}` : "Your plan"}</h1>
        </div>
        {saving ? <span className="widget-stat">Saving…</span> : null}
      </header>
      {error ? (
        <div className="error-banner" role="alert">
          {error}
        </div>
      ) : null}
      {loaded === null ? (
        <div className="dash-grid" aria-busy="true">
          <div className="widget skeleton w-full" />
          <div className="widget skeleton w-third" />
          <div className="widget skeleton w-wide" />
        </div>
      ) : "error" in loaded ? (
        <div className="error-banner" role="alert">
          {loaded.error}
        </div>
      ) : (
        <div className="dash-grid">
          <Priorities plan={loaded.plan} />
          <SavingsTarget key={`target-${loaded.plan.savings.monthly_target_paise}`} plan={loaded.plan} save={save} />
          {/* Remounts when the saved budget changes, so the inputs start from what was saved. */}
          <Budget
            key={`${loaded.plan.budget.status}-${loaded.plan.budget.lines.map((l) => l.budget_paise).join("-")}`}
            plan={loaded.plan}
            save={save}
          />
          <Goals plan={loaded.plan} save={save} />
          <Protection plan={loaded.plan} />
        </div>
      )}
    </main>
  );
}
