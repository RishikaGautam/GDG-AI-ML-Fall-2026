import { useState } from "react";
import { newDebate } from "./store.js";

export default function Setup({ debate, setDebate }) {
  const [a, setA] = useState("Person A");
  const [b, setB] = useState("Person B");
  const [topic, setTopic] = useState("");

  const start = (e) => {
    e.preventDefault();
    setDebate(newDebate(a.trim() || "Person A", b.trim() || "Person B", topic.trim()));
    location.hash = "/debate";
  };

  return (
    <form className="card setup" onSubmit={start}>
      <h1>New debate</h1>
      <div className="sides">
        <label className="side-a">Side A<input value={a} onChange={(e) => setA(e.target.value)} /></label>
        <span className="vs">vs</span>
        <label className="side-b">Side B<input value={b} onChange={(e) => setB(e.target.value)} /></label>
      </div>
      <label>Motion / topic <span className="muted">(optional)</span>
        <input value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="This house would…" />
      </label>
      {debate?.turns.length > 0 && (
        <p className="warn">Starting a new debate replaces the current one ({debate.turns.length} turns).</p>
      )}
      <div className="actions">
        <button className="btn primary big" type="submit">Start — {a.trim() || "Person A"} speaks first</button>
      </div>
    </form>
  );
}
