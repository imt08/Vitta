import { ReactNode } from "react";

// A page that's planned but not built yet: says plainly what it will hold.
export function ComingNext({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Coming next</p>
          <h1>{title}</h1>
        </div>
      </header>
      <div className="widget coming-next">{children}</div>
    </main>
  );
}
