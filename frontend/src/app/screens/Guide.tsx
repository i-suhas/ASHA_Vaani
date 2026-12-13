import { useState } from 'react';
import raw from '../../config/deployment.json';
import { answerOnDevice, NO_PRESCRIBE_TEXT, NOT_FOUND_TEXT, URGENT_TEXT } from '../../services/knowledge';
import type { DeploymentConfig } from '../../types';
import { ApiError, post } from '../api';
import { say } from '../device';
import { L } from '../i18n';
import { useStore } from '../store';
import { Card, Notice, Page, Spinner } from '../ui/kit';
import { VoiceInput } from '../ui/VoiceInput';

const cfg = raw as unknown as DeploymentConfig;
interface Cite { title: string; document?: string; publisher?: string | null; version?: string | null; page?: number | null; section?: string | null; kind: string; source_url?: string | null; excerpt?: string }
export interface GuidanceOut { found: boolean; answer: string | null; mode: string; citations: Cite[]; urgent: string[]; prescribing: boolean; message?: string; offline?: boolean }

export async function askGuidance(q: string, lang: any, online: boolean): Promise<GuidanceOut> {
  if (online) {
    try {
      return await post<GuidanceOut>('/api/rag/query', { question: q, lang });
    } catch (e) {
      if (!(e instanceof ApiError && e.offline)) throw e;
    }
  }
  const a = answerOnDevice(q, lang, cfg);
  return { found: a.found, answer: a.text, mode: 'device', citations: a.citations as Cite[], urgent: a.urgent, prescribing: a.prescribing, offline: true };
}

export function GuidanceView({ g }: { g: GuidanceOut }) {
  const lang = useStore((s) => s.lang);
  return (
    <div className="space-y-3">
      {g.urgent.length > 0 && <Notice tone="error"><b>{URGENT_TEXT[lang]}</b></Notice>}
      {g.prescribing && <Notice tone="warn">{NO_PRESCRIBE_TEXT[lang]}</Notice>}
      {g.found && g.answer ? <p className="text-lead">{g.answer}</p> : <Notice>{g.message ?? NOT_FOUND_TEXT[lang]}</Notice>}
      <p className="text-[0.8125rem] text-ink-mute">
        {g.mode === 'llm_grounded' ? 'Written by an AI model from the sources below; every claim is cited. Check with your ANM before acting.' : g.mode === 'extractive' ? 'Quoted from the closest approved passage (no AI writing).' : g.mode === 'device' ? 'Offline: from the summary pack stored on this phone.' : ''}
      </p>
      {g.citations.length > 0 && (
        <ol className="space-y-2">
          {g.citations.map((c, i) => (
            <li key={i} className="rounded-xl border border-rule p-3 text-cap">
              <b>[{i + 1}] {c.title}</b>{c.section ? ` — ${c.section}` : ''}{c.page ? `, page ${c.page}` : ''}
              <span className="block text-ink-mute">{[c.publisher, c.version && `v${c.version}`, c.kind === 'summary' ? 'plain-language summary' : 'official document'].filter(Boolean).join(' · ')}</span>
              {c.source_url && <a className="font-bold text-brand underline" href={c.source_url} target="_blank" rel="noreferrer">Open source</a>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export default function Guide() {
  const { lang, online } = useStore();
  const [q, setQ] = useState('');
  const [g, setG] = useState<GuidanceOut | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function ask(text: string) {
    setBusy(true);
    setErr(null);
    try {
      const r = await askGuidance(text, lang, online);
      setG(r);
      if (r.found && r.answer) void say(r.answer.replace(/\[\d+\]/g, ''), lang);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Page title={L(lang, 'guide')} sub="Answers come only from approved guideline documents, never from patient records. Vaani does not diagnose or prescribe.">
      <div className="grid gap-4 lg:grid-cols-[1fr_1fr]">
        <Card title={L(lang, 'ask')}>
          <VoiceInput value={q} onChange={setQ} onSubmit={ask} submitLabel={L(lang, 'send')} rows={2} placeholder="e.g. What are the danger signs in pregnancy?" />
        </Card>
        <Card title="Answer">
          {busy ? <Spinner label="Searching the guidelines…" /> : err ? <Notice tone="error">{err}</Notice> : g ? <GuidanceView g={g} /> : <p className="text-ink-mute">Ask a question to see the answer and its sources.</p>}
        </Card>
      </div>
    </Page>
  );
}
