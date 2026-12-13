/**
 * Device services: real GPS position (with accuracy and timestamp), server speech-to-text, and voice output.
 * Nothing here invents a location or a transcript: failures are returned to the caller to show.
 */
import { tts } from '../services/tts';
import type { Lang } from '../types';
import { ApiError, request } from './api';
import { local } from './local';
import { useStore, type Position } from './store';

export class LocationError extends Error {
  constructor(public code: 'denied' | 'unavailable' | 'timeout' | 'unsupported', message: string) {
    super(message);
  }
}

/** Ask the browser for a fresh GPS fix. Saves it as the last known position (shown later as "cached", with its age). */
export function getPosition(opts: { highAccuracy?: boolean; timeoutMs?: number } = {}): Promise<Position> {
  return new Promise((resolve, reject) => {
    if (!('geolocation' in navigator)) return reject(new LocationError('unsupported', 'This browser cannot read your location.'));
    navigator.geolocation.getCurrentPosition(
      (p) => {
        const pos: Position = { lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: Math.round(p.coords.accuracy), at: new Date(p.timestamp).toISOString(), source: 'gps' };
        useStore.setState({ position: pos });
        void local.setMeta('position', pos);
        resolve(pos);
      },
      (e) =>
        reject(
          e.code === e.PERMISSION_DENIED
            ? new LocationError('denied', 'Location permission is off. Allow location for this site in the browser settings, or enter the place by hand.')
            : e.code === e.TIMEOUT
              ? new LocationError('timeout', 'Could not get a GPS fix in time. Move outdoors or try again.')
              : new LocationError('unavailable', 'Location is unavailable on this device right now.'),
        ),
      { enableHighAccuracy: opts.highAccuracy ?? true, timeout: opts.timeoutMs ?? 15000, maximumAge: 0 },
    );
  });
}

export async function lastKnownPosition(): Promise<Position | null> {
  const p = await local.meta<Position>('position');
  return p ? { ...p, source: 'cached' } : null;
}

export async function permissionState(): Promise<PermissionState | 'unsupported'> {
  try {
    return (await navigator.permissions.query({ name: 'geolocation' as PermissionName })).state;
  } catch {
    return 'unsupported';
  }
}

// ───────── speech ─────────

export interface SpeechStatus {
  data_processing_approved: boolean;
  stt_provider: string;
  tts_provider: string;
  stt: Record<string, { configured: boolean; languages: string[] }>;
  tts: Record<string, { configured: boolean; languages: string[] }>;
}

let statusCache: { at: number; s: SpeechStatus } | null = null;
export async function speechStatus(force = false): Promise<SpeechStatus | null> {
  if (!force && statusCache && Date.now() - statusCache.at < 60000) return statusCache.s;
  try {
    const s = await request<SpeechStatus>('GET', '/api/speech/status');
    statusCache = { at: Date.now(), s };
    return s;
  } catch {
    return null;
  }
}

export function serverSttReady(s: SpeechStatus | null): { ok: boolean; reason?: string } {
  if (!s) return { ok: false, reason: 'Server speech status unknown (offline?)' };
  if (!s.data_processing_approved) return { ok: false, reason: 'Cloud speech is switched off until the organisation approves data processing.' };
  if (!s.stt[s.stt_provider]?.configured) return { ok: false, reason: `Speech provider "${s.stt_provider}" has no API key on the server.` };
  return { ok: true };
}

export async function transcribe(wav: Blob, lang: string, provider?: string): Promise<{ text: string; provider: string; language: string | null; latency_ms: number }> {
  const fd = new FormData();
  fd.append('audio', wav, 'speech.wav');
  fd.append('lang', lang);
  if (provider) fd.append('provider', provider);
  return request('POST', '/api/speech/transcribe', undefined, { form: fd, timeoutMs: 60000 });
}

/** Speak text: server voice when configured (better Indian-language voices), otherwise the phone's own voice. */
export async function say(text: string, lang: Lang) {
  const s = await speechStatus();
  if (s?.data_processing_approved && s.tts_provider !== 'none' && s.tts[s.tts_provider]?.configured && s.tts[s.tts_provider].languages.includes(lang)) {
    try {
      const r = await request<{ audio_base64: string; mime: string }>('POST', '/api/speech/synthesize', { text, lang });
      const a = new Audio(`data:${r.mime};base64,${r.audio_base64}`);
      // resolve only when playback ENDS, so a voice conversation never listens while Vaani is still talking
      await new Promise<void>((res) => {
        const t = setTimeout(res, 30000);
        a.onended = a.onerror = () => (clearTimeout(t), res());
        a.play().catch(() => (clearTimeout(t), res()));
      });
      return;
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
    }
  }
  await tts.speak(text, lang);
}
