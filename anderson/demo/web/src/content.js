export const TITLE = "DebateLens";

export const TAGLINE = "By: NYU GDG ML Team F26";

export const RESEARCH_QUESTION =
  "Can a speech-emotion model trained on acted speech (CREMA-D) recognize emotion in real debate speech — and how does vocal emotion differ between debaters?";

export const METHODOLOGY = [
  "Collect debate audio from political debates and high-school/college competitions.",
  "Cut it into ~4 s single-speaker clips.",
  "Team members rate each clip's emotion (6 CREMA-D emotions: angry, disgusted, afraid, happy, neutral, sad) and strength; 2+ raters per clip.",
  "Train a speech-emotion model (WavLM) on CREMA-D crowd votes, fine-tune it on our rated debate clips, and test it on debates it never saw.",
  "This demo: score live speech in 3 s windows and compare speakers.",
];

export const START_LABEL = "Start a new debate";

export const ANALYSIS_CAPTION =
  "Exploratory demo. Scores come from a model trained mostly on acted speech (fine-tuned on a small set of rated debate clips) and may not reflect how speakers actually felt. Vocal emotion says nothing about who won the debate.";
