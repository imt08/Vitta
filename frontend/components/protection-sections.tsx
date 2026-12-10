"use client";

import { ReactNode } from "react";

import { useAsk } from "@/components/app-shell";
import { Meter } from "@/components/charts";
import { Status, Tone } from "@/components/status";
import { Protection } from "@/lib/api";
import { parseDay, rupees } from "@/lib/format";

// Protection on the Wealth page: the verdict and gaps, life cover against need, health cover
// person by person, and what each policy costs for the cover it gives. All from
// GET /v1/protection. Policies Vitta can't see are "not known", never "no cover".

const monthYear = new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" });

const SEVERITY: Record<Protection["gaps"][number]["severity"], [Tone, string]> = {
  high: ["critical", "Important"],
  medium: ["warning", "Worth fixing"],
  low: ["neutral", "Small fix"],
};

const PERSON: Record<Protection["people"][number]["status"], [Tone, string]> = {
  own: ["good", "Covered"],
  employer_only: ["warning", "Employer only"],
  none: ["critical", "No cover"],
  unknown: ["neutral", "Not known"],
};

const RELATION: Record<string, string> = {
  self: "You",
  spouse: "Spouse",
  child: "Child",
  parent: "Parent",
  sibling: "Sibling",
  other: "Family",
};

function Section({
  title,
  ask,
  className = "",
  aside,
  id,
  children,
}: {
  title: string;
  ask?: string;
  className?: string;
  aside?: ReactNode;
  id?: string;
  children: ReactNode;
}) {
  const askVitta = useAsk();
  return (
    <section className={`widget ${className}`} id={id}>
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

export function ProtectionSections({ data }: { data: Protection }) {
  const [tone, label]: [Tone, string] =
    data.met === true ? ["good", "Covered"] : data.met === false ? ["warning", "Gaps"] : ["neutral", "Not known"];

  if (data.status === "missing") {
    return (
      <Section
        title="Protection"
        id="protection"
        ask="What insurance should someone like me have?"
        className="w-full"
        aside={<Status tone={tone} label={label} />}
      >
        <div className="widget-empty">
          <p>Vitta can&apos;t see your policies yet.</p>
          <span>{data.unlock ?? "Add your policies to check your cover against what you need."}</span>
        </div>
        <ul className="guide-list">
          {data.guides.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      </Section>
    );
  }

  const lifeShare =
    data.life.need_paise && data.life.cover_paise !== null ? data.life.cover_paise / data.life.need_paise : null;
  const costliest = Math.max(1, ...data.policies.map((p) => p.per_lakh_paise ?? 0));

  return (
    <>
      <Section
        title="Protection"
        id="protection"
        ask="What should I fix first in my insurance?"
        className="w-full"
        aside={<Status tone={tone} label={label} />}
      >
        {data.gaps.length ? (
          <ol className="gap-list">
            {data.gaps.map((gap) => {
              const [gTone, gLabel] = SEVERITY[gap.severity];
              return (
                <li key={gap.key}>
                  <div className="gap-head">
                    <h3>{gap.title}</h3>
                    <Status tone={gTone} label={gLabel} />
                  </div>
                  <p>{gap.detail}</p>
                </li>
              );
            })}
          </ol>
        ) : (
          <p className="widget-note strong">{data.summary}</p>
        )}
        {data.yearly_premiums_paise ? (
          <p className="chart-foot">
            {rupees(data.yearly_premiums_paise)} a year in premiums across {data.policies.filter((p) => p.yearly_premium_paise).length}{" "}
            policies you pay for.
          </p>
        ) : null}
      </Section>

      <Section title="Life cover" ask="How much life cover do I really need?" className="w-half">
        {data.life.needed && data.life.need_paise ? (
          <>
            <div className="meter-block">
              <span className="meter-head">
                <span>Term cover against the usual guide</span>
                <span className="meter-value">
                  {rupees(data.life.cover_paise ?? 0)}
                  <small> / {rupees(data.life.need_paise)}</small>
                </span>
              </span>
              <Meter value={data.life.cover_paise ?? 0} total={data.life.need_paise} />
              <small className="meter-caption">
                {lifeShare !== null && lifeShare >= 1 ? (
                  <Status tone="good" label="Meets the guide" />
                ) : (
                  <Status tone="warning" label={`${rupees(data.life.gap_paise ?? 0)} short`} />
                )}
              </small>
            </div>
            <dl className="part-list">
              <div>
                <dt>Yearly income</dt>
                <dd>{rupees(data.life.yearly_income_paise ?? 0)}</dd>
              </div>
              <div>
                <dt>Cover as years of income</dt>
                <dd>{data.life.multiple !== null ? `${data.life.multiple}×` : "—"}</dd>
              </div>
              <div>
                <dt>Loans still owed</dt>
                <dd>{rupees(data.life.loans_paise ?? 0)}</dd>
              </div>
            </dl>
            <p className="chart-foot">
              Depending on your income: {data.life.dependents.join(", ")}. The guide is about ten years of income plus
              loans still owed.
            </p>
          </>
        ) : (
          <>
            <p className="widget-note strong">{data.life.summary}</p>
            {data.life.cover_paise ? (
              <p className="widget-note">You have {rupees(data.life.cover_paise)} of term cover already.</p>
            ) : null}
          </>
        )}
      </Section>

      <Section title="Health cover, person by person" ask="Is everyone in my family covered for health?" className="w-half">
        <ul className="item-list people-list">
          {data.people.map((person) => {
            const [pTone, pLabel] = PERSON[person.status];
            return (
              <li key={person.name}>
                <span className="item-name">
                  {person.name}
                  <small>
                    {RELATION[person.relation] ?? person.relation}
                    {person.age !== null ? `, ${person.age}` : ""}
                    {person.employer_paise ? ` · employer ${rupees(person.employer_paise)}` : ""}
                  </small>
                  {person.note ? <small className="person-note">{person.note}</small> : null}
                </span>
                <span className="person-cover">
                  <Status tone={pTone} label={pLabel} />
                  {person.own_paise ? <span className="item-amount">{rupees(person.own_paise)}</span> : null}
                </span>
              </li>
            );
          })}
        </ul>
      </Section>

      {data.policies.length ? (
        <Section title="Policies and what they cost" ask="Am I paying too much for any of my policies?" className="w-full">
          <div className="heat-scroll">
          <table className="holdings-table policy-table">
            <caption className="sr-only">Each policy, its cover and what it costs</caption>
            <thead>
              <tr>
                <th scope="col">Policy</th>
                <th scope="col">Cover</th>
                <th scope="col">Premium a year</th>
                <th scope="col" className="spark-col">
                  Cost per ₹1 lakh of cover
                </th>
              </tr>
            </thead>
            <tbody>
              {data.policies.map((p) => (
                <tr key={p.id}>
                  <th scope="row">
                    {p.label} · {p.insurer}
                    <small>
                      {p.covers.length ? `Covers ${p.covers.join(", ")}` : ""}
                      {p.employer_provided ? " · from your employer" : ""}
                      {p.renewal_date ? ` · renews ${monthYear.format(parseDay(p.renewal_date))}` : ""}
                      {p.maturity_date ? ` · matures ${monthYear.format(parseDay(p.maturity_date))}` : ""}
                    </small>
                    <span className="policy-flags">
                      {p.mixed ? <Status tone="warning" label="Insurance and investment mixed" /> : null}
                      {p.nominee_set === false ? <Status tone="warning" label="No nominee" /> : null}
                    </span>
                  </th>
                  <td>{rupees(p.cover_paise)}</td>
                  <td>{p.yearly_premium_paise ? rupees(p.yearly_premium_paise) : p.employer_provided ? "Paid by employer" : "—"}</td>
                  <td className="spark-col">
                    {p.per_lakh_paise ? (
                      <span className="cost-bar">
                        <span className="rank-track" aria-hidden="true">
                          <span style={{ width: `${(p.per_lakh_paise / costliest) * 100}%` }} />
                        </span>
                        {rupees(p.per_lakh_paise)}
                      </span>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
          {data.renewals.length ? (
            <p className="widget-note">
              Renewing soon:{" "}
              {data.renewals
                .map((r) => `${r.label} (${r.insurer}) on ${monthYear.format(parseDay(r.renewal_date ?? data.as_of))}`)
                .join(", ")}
              .
            </p>
          ) : null}
          <ul className="guide-list">
            {data.guides.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        </Section>
      ) : null}
    </>
  );
}
