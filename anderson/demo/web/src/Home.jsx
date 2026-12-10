import { TITLE, TAGLINE, RESEARCH_QUESTION, METHODOLOGY, START_LABEL } from "./content.js";
import EmotionBubbles from "./EmotionBubbles.jsx";

const HERO_MIX = { NEU: 0.46, ANG: 0.2, HAP: 0.14, SAD: 0.09, FEA: 0.06, DIS: 0.05 };

export default function Home({ debate, info }) {
  return (
    <div className="home">
      <section className="hero">
        <div className="hero-text">
          <h1>{TITLE}</h1>
          <p className="tagline">{TAGLINE}</p>
          <div className="actions">
            <a className="btn primary big" href="#/new">{START_LABEL}</a>
            {debate && <a className="btn big" href="#/debate">Resume debate</a>}
          </div>
        </div>
        <EmotionBubbles mix={HERO_MIX} size={380} />
      </section>

      <section className="card">
        <h2>Research question</h2>
        <p className="question">{RESEARCH_QUESTION}</p>
      </section>

      <section className="card">
        <h2>Methodology</h2>
        <ol className="steps">
          {METHODOLOGY.map((s, i) => <li key={i}>{s}</li>)}
        </ol>
      </section>

      <footer className="footnote">
        Model: {info ? info.model : "…"}
        {info?.fake && <span className="badge-fake">FAKE SCORER</span>}
      </footer>
    </div>
  );
}
