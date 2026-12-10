export const RATE = 16000;

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(2048); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) for (let i = 0; i < ch.length; i++) {
      this.buf[this.n++] = ch[i];
      if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice()); this.n = 0; }
    }
    return true;
  }
}
registerProcessor("tap", Tap);
`;

/** Resample mono PCM to 16 kHz: box-filter average when downsampling, linear interpolation otherwise. */
export function to16k(input, fromRate) {
  if (fromRate === RATE) return input;
  const ratio = fromRate / RATE;
  const out = new Float32Array(Math.floor(input.length / ratio));
  if (ratio > 1) {
    for (let i = 0; i < out.length; i++) {
      const a = Math.floor(i * ratio), b = Math.min(input.length, Math.floor((i + 1) * ratio));
      let s = 0;
      for (let j = a; j < b; j++) s += input[j];
      out[i] = b > a ? s / (b - a) : input[a];
    }
  } else {
    for (let i = 0; i < out.length; i++) {
      const x = i * ratio, j = Math.floor(x), t = x - j;
      out[i] = input[j] * (1 - t) + (input[j + 1] ?? input[j]) * t;
    }
  }
  return out;
}

/** Open the microphone. Keeps only the last `keepSec` seconds of audio. */
export async function openMic(keepSec = 4) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
  });
  const ctx = new AudioContext();
  const sr = ctx.sampleRate;
  const src = ctx.createMediaStreamSource(stream);
  const mute = ctx.createGain();
  mute.gain.value = 0;
  mute.connect(ctx.destination);

  let chunks = [], kept = 0, total = 0, level = 0;
  const onChunk = (buf) => {
    chunks.push(buf);
    kept += buf.length;
    total += buf.length;
    while (kept - chunks[0].length >= keepSec * sr) kept -= chunks.shift().length;
    let s = 0;
    for (let i = 0; i < buf.length; i++) s += buf[i] * buf[i];
    const db = 10 * Math.log10(s / buf.length + 1e-10);
    level = Math.max(Math.min(1, Math.max(0, (db + 60) / 60)), level * 0.85);
  };

  let node;
  try {
    const url = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
    await ctx.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    node = new AudioWorkletNode(ctx, "tap");
    node.port.onmessage = (e) => onChunk(e.data);
  } catch {
    node = ctx.createScriptProcessor(2048, 1, 1);
    node.onaudioprocess = (e) => onChunk(e.inputBuffer.getChannelData(0).slice());
  }
  src.connect(node);
  node.connect(mute);
  if (ctx.state === "suspended") await ctx.resume();

  return {
    elapsed: () => total / sr,
    level: () => level,
    /** Last `sec` seconds as 16 kHz PCM, with its time span [t0, t1] since recording started. */
    tail(sec) {
      const all = new Float32Array(kept);
      let o = 0;
      for (const c of chunks) { all.set(c, o); o += c.length; }
      const n = Math.min(all.length, Math.round(sec * sr));
      const t1 = total / sr;
      return { pcm: to16k(all.subarray(all.length - n), sr), t0: t1 - n / sr, t1 };
    },
    stop() {
      node.disconnect();
      src.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      ctx.close();
    },
  };
}

/** Decode any browser-playable audio file to mono 16 kHz Float32 PCM. */
export async function decodeFile(file) {
  const bytes = await file.arrayBuffer();
  const ctx = new AudioContext();
  let decoded;
  try { decoded = await ctx.decodeAudioData(bytes); } finally { ctx.close(); }

  const mono = new Float32Array(decoded.length);
  for (let c = 0; c < decoded.numberOfChannels; c++) {
    const ch = decoded.getChannelData(c);
    for (let i = 0; i < ch.length; i++) mono[i] += ch[i] / decoded.numberOfChannels;
  }
  const off = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * RATE)), RATE);
  const buf = off.createBuffer(1, mono.length, decoded.sampleRate);
  buf.copyToChannel(mono, 0);
  const node = off.createBufferSource();
  node.buffer = buf;
  node.connect(off.destination);
  node.start();
  return (await off.startRendering()).getChannelData(0);
}
