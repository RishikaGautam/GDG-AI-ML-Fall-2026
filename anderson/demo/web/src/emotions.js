export const EMOTIONS = ["NEU", "ANG", "DIS", "FEA", "HAP", "SAD"];

export const EMO = {
  NEU: { name: "Neutral", color: "#9aa0a6", more: "more neutral" },
  ANG: { name: "Angry", color: "#e5484d", more: "angrier" },
  DIS: { name: "Disgusted", color: "#46a758", more: "more disgusted" },
  FEA: { name: "Afraid", color: "#8e4ec6", more: "more afraid" },
  HAP: { name: "Happy", color: "#f5a524", more: "happier" },
  SAD: { name: "Sad", color: "#3e7bfa", more: "sadder" },
};

export const SIDES = ["a", "b"];
export const SIDE_COLOR = { a: "#0e7490", b: "#a21caf" };
export const other = (side) => (side === "a" ? "b" : "a");
