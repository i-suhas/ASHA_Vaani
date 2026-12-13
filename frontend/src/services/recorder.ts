/**
 * Microphone capture for server-side STT (Wispr Flow API / Sarvam / Whisper):
 *  - energy-based voice-activity detection with an adaptive noise floor
 *  - auto-stop after `silenceMs` of silence once speech has started (or push-to-talk release)
 *  - barge-in: `onSpeechStart` fires so the caller can stop text-to-speech when the user interrupts
 *  - output: 16 kHz mono 16-bit PCM WAV (what Wispr Flow's REST API expects)
 * Raw audio lives only in memory and is dropped after upload.
 */
export interface RecorderEvents {
  onLevel?(rms: number, speaking: boolean): void;
  onSpeechStart?(): void;
  onStop?(wav: Blob | null, reason: 'silence' | 'manual' | 'max' | 'nospeech'): void;
}

export interface RecorderHandle {
  stop(): void;
  cancel(): void;
}

export async function startRecorder(opts: { silenceMs: number; maxMs?: number; pushToTalk?: boolean }, ev: RecorderEvents): Promise<RecorderHandle> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
  const AC = window.AudioContext ?? (window as any).webkitAudioContext;
  const ctx: AudioContext = new AC();
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  let floor = 0.008;
  let speaking = false;
  let heardSpeech = false;
  let lastVoice = performance.now();
  const started = performance.now();
  let finished = false;

  const finish = (reason: 'silence' | 'manual' | 'max' | 'nospeech', keep = true) => {
    if (finished) return;
    finished = true;
    proc.disconnect();
    src.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    const rate = ctx.sampleRate;
    void ctx.close();
    if (!keep || !heardSpeech) {
      chunks.length = 0;
      ev.onStop?.(null, keep ? 'nospeech' : reason);
      return;
    }
    const wav = encodeWav(resample(concat(chunks), rate, 16000), 16000);
    chunks.length = 0;
    ev.onStop?.(wav, reason);
  };

  proc.onaudioprocess = (e) => {
    const data = e.inputBuffer.getChannelData(0);
    chunks.push(new Float32Array(data));
    let sum = 0;
    for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
    const rms = Math.sqrt(sum / data.length);
    const now = performance.now();
    const isVoice = rms > Math.max(0.015, floor * 3);
    if (!isVoice) floor = floor * 0.95 + rms * 0.05; // adapt to background noise
    if (isVoice) {
      lastVoice = now;
      if (!speaking) {
        speaking = true;
        if (!heardSpeech) ev.onSpeechStart?.();
        heardSpeech = true;
      }
    } else if (speaking && now - lastVoice > 250) speaking = false;
    ev.onLevel?.(rms, speaking);
    if (!opts.pushToTalk && heardSpeech && now - lastVoice > opts.silenceMs) finish('silence');
    if (!opts.pushToTalk && !heardSpeech && now - started > 8000) finish('nospeech');
    if (now - started > (opts.maxMs ?? 30000)) finish('max');
  };
  src.connect(proc);
  proc.connect(ctx.destination);
  return { stop: () => finish('manual'), cancel: () => finish('manual', false) };
}

function concat(parts: Float32Array[]) {
  const n = parts.reduce((a, p) => a + p.length, 0);
  const out = new Float32Array(n);
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

export function resample(input: Float32Array, from: number, to: number): Float32Array {
  if (from === to) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    // box-filter average to avoid aliasing when downsampling
    const a = Math.floor(i * ratio);
    const b = Math.min(input.length, Math.floor((i + 1) * ratio));
    let s = 0;
    for (let k = a; k < b; k++) s += input[k];
    out[i] = s / Math.max(1, b - a);
  }
  return out;
}

export function encodeWav(samples: Float32Array, rate: number): Blob {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, 'RIFF');
  v.setUint32(4, 36 + samples.length * 2, true);
  w(8, 'WAVE');
  w(12, 'fmt ');
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  w(36, 'data');
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: 'audio/wav' });
}
