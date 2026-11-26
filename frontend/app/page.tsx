import Link from "next/link";

export default function Home() {
  return (
    <main className="landing-shell">
      <nav className="landing-nav">
        <div className="brand-mark" aria-hidden="true">
          V
        </div>
        <span className="brand-name">Vitta</span>
      </nav>
      <section className="hero">
        <p className="eyebrow">A calmer relationship with money</p>
        <h1>Know where you stand,<br />without the spreadsheet anxiety.</h1>
        <p className="hero-copy">
          Vitta looks across your financial life, finds the patterns worth noticing, and helps you
          make the next decision with a little more confidence.
        </p>
        <Link className="primary-link" href="/chat">
          Open your money space <span aria-hidden="true">→</span>
        </Link>
        <p className="dev-note">Local development preview · seeded demo data</p>
      </section>
      <div className="hero-orbit orbit-one" />
      <div className="hero-orbit orbit-two" />
    </main>
  );
}
