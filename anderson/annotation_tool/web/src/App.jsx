import { useEffect, useState } from "react";
import Login from "./Login.jsx";
import Home from "./Home.jsx";
import Rounds from "./Rounds.jsx";
import Round from "./Round.jsx";
import Annotate from "./Annotate.jsx";
import Admin from "./Admin.jsx";
import { getAnnotator } from "./api.js";

function currentRoute() {
  return window.location.hash.replace(/^#\/?/, "").split("?")[0];
}

export default function App() {
  const [route, setRoute] = useState(currentRoute());

  useEffect(() => {
    const onHash = () => { setRoute(currentRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  if (route === "admin") return <Admin />;
  if (!getAnnotator()) return <Login onDone={() => setRoute(currentRoute())} />;

  const [head, ...rest] = route.split("/");
  if (head === "rounds") return <Rounds />;
  if (head === "round" && rest.length) return <Round key={rest.join("/")} roundId={decodeURIComponent(rest.join("/"))} />;
  if (head === "rate" || head === "annotate") return <Annotate />;
  return <Home />;
}
