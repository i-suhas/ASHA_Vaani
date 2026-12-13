/**
 * On-device guideline retrieval (offline cache of the knowledge pack). Same approach as the backend:
 * BM25 over multilingual tokens + cross-lingual keyword map + lexicon expansion, fused with RRF.
 * Knowledge is kept strictly apart from patient records — nothing here reads visits.
 *
 * Safety: urgent-sign detection is deterministic (danger terms from the deployment lexicon), so urgent
 * guidance never depends on retrieval quality or an LLM.
 */
import pack from '../config/knowledge.json';
import type { DeploymentConfig, Lang, ProgramId } from '../types';
import { matchConfidence, normalizeWord, tokenize } from './textUtils';

export interface Card {
  id: string;
  programs: ProgramId[];
  title: Record<Lang, string>;
  keywords: string[];
  lexicon: string[];
  source: { title: string; publisher: string; section?: string };
  body: string;
  simple: Record<Lang, string>;
  teachback: { q: Record<Lang, string>; answer: 'yes' | 'no' };
}

export interface Citation {
  title: string;
  publisher?: string | null;
  version?: string | null;
  page?: number | null;
  section?: string | null;
  kind: 'summary' | 'pdf';
}

export interface GuideAnswer {
  found: boolean;
  text: string | null;
  card?: Card;
  citations: Citation[];
  alternatives: Card[];
  urgent: string[]; // lexicon ids of danger signs detected in the question
  prescribing: boolean;
  source: 'device' | 'server';
  score: number;
}

export const PACK = pack as unknown as { pack_version: string; notice: string; cards: Card[] };
const STOP = new Set('a an the is are was of to in on for and or with what when how should does do i we she he it her his can my be at by if as not this that from which who give get kya hai ka ki ke ko se me mein aur'.split(' '));
const FLOOR = 0.6;

function toks(s: string): string[] {
  return tokenize(s)
    .map((t) => t.norm)
    .filter((t) => t.length > 1 && !STOP.has(t));
}

interface Doc {
  card: Card;
  toks: string[];
}
let docs: Doc[] | null = null;
let df = new Map<string, number>();
let avgdl = 1;

function index() {
  if (docs) return docs;
  docs = PACK.cards.map((card) => ({
    card,
    toks: toks([card.body, ...Object.values(card.simple), ...Object.values(card.title), ...card.keywords].join(' ')),
  }));
  df = new Map();
  for (const d of docs) for (const t of new Set(d.toks)) df.set(t, (df.get(t) ?? 0) + 1);
  avgdl = docs.reduce((a, d) => a + d.toks.length, 0) / docs.length;
  return docs;
}

function bm25(q: string[], d: Doc) {
  const n = docs!.length;
  const tf = new Map<string, number>();
  for (const t of d.toks) tf.set(t, (tf.get(t) ?? 0) + 1);
  let s = 0;
  for (const t of q) {
    // prefix match tolerates Indic case endings (ಮಗುವಿಗೆ ~ ಮಗು)
    let f = tf.get(t) ?? 0;
    if (!f && t.length >= 4) for (const [k, v] of tf) if (k.length >= 3 && (t.startsWith(k) || k.startsWith(t))) f += v * 0.6;
    if (!f) continue;
    const dfi = df.get(t) ?? 1;
    const idf = Math.log(1 + (n - dfi + 0.5) / (dfi + 0.5));
    s += (idf * f * 2.4) / (f + 1.4 * (0.25 + (0.75 * d.toks.length) / avgdl));
  }
  return s;
}

/** Lexicon ids (symptoms etc.) mentioned in the question, in any configured language, with fuzzy matching. */
export function lexiconHits(question: string, cfg: DeploymentConfig): string[] {
  const words = tokenize(question).map((t) => t.norm);
  const hits = new Set<string>();
  for (const e of cfg.lexicon) {
    const terms = Object.values(e.terms).flat().concat(Object.values(e.label));
    for (const term of terms) {
      const tt = normalizeWord(term ?? '');
      if (!tt) continue;
      const parts = tt.split(/\s+/);
      for (let i = 0; i + parts.length <= words.length; i++) {
        const heard = words.slice(i, i + parts.length).join(' ');
        if (matchConfidence(heard, parts.join(' ')) >= 0.86) hits.add(e.id);
      }
    }
  }
  return [...hits];
}

const PRESCRIBE = /\b(dose|dosage|mg\b|prescri|which medicine should|kitni goli|kaunsi dawa|antibiotic|कितनी गोली|कौन सी दवा)/i;

export function searchCards(question: string, lang: Lang, cfg: DeploymentConfig, program?: ProgramId | null) {
  const all = index().filter((d) => !program || d.card.programs.includes(program));
  const q = toks(question);
  const qn = question.toLowerCase();
  const lex = lexiconHits(question, cfg);
  const rank = (scores: [string, number][]) => scores.filter((x) => x[1] > 0).sort((a, b) => b[1] - a[1]);
  const r1 = rank(all.map((d) => [d.card.id, bm25(q, d)]));
  const r2 = rank(all.map((d) => [d.card.id, d.card.keywords.filter((k) => k && qn.includes(k.toLowerCase())).length]));
  const r3 = rank(all.map((d) => [d.card.id, d.card.lexicon.filter((l) => lex.includes(l)).length]));
  const fused = new Map<string, number>();
  for (const r of [r1, r2, r3]) r.slice(0, 10).forEach(([id], i) => fused.set(id, (fused.get(id) ?? 0) + 10 / (10 + i)));
  const ranked = [...fused.entries()].sort((a, b) => b[1] - a[1]);
  void lang;
  return { ranked: ranked.map(([id, s]) => ({ card: PACK.cards.find((c) => c.id === id)!, score: s })), lex };
}

export function answerOnDevice(question: string, lang: Lang, cfg: DeploymentConfig, program?: ProgramId | null): GuideAnswer {
  const { ranked, lex } = searchCards(question, lang, cfg, program);
  const urgent = lex.filter((id) => cfg.lexicon.find((e) => e.id === id)?.danger);
  const top = ranked[0];
  const prescribing = PRESCRIBE.test(question);
  if (!top || top.score < FLOOR) return { found: false, text: null, citations: [], alternatives: [], urgent, prescribing, source: 'device', score: top?.score ?? 0 };
  return {
    found: true,
    text: top.card.simple[lang] ?? top.card.simple.en,
    card: top.card,
    citations: [{ title: top.card.source.title, publisher: top.card.source.publisher, section: top.card.source.section, version: PACK.pack_version, kind: 'summary' }],
    alternatives: ranked.slice(1, 3).map((r) => r.card),
    urgent,
    prescribing,
    source: 'device',
    score: Math.round(top.score * 100) / 100,
  };
}

export const URGENT_TEXT: Record<Lang, string> = {
  en: 'This may be a danger sign. Do not wait — arrange transport to the nearest facility now (call 108 in an emergency) and inform the ANM.',
  hi: 'यह खतरे का लक्षण हो सकता है। इंतज़ार न करें — अभी नज़दीकी अस्पताल ले जाएँ (आपात स्थिति में 108 पर कॉल करें) और ANM को बताएँ।',
  kn: 'ಇದು ಅಪಾಯದ ಚಿಹ್ನೆ ಆಗಿರಬಹುದು. ಕಾಯಬೇಡಿ — ಈಗಲೇ ಹತ್ತಿರದ ಆಸ್ಪತ್ರೆಗೆ ಕರೆದೊಯ್ಯಿರಿ (ತುರ್ತು ಸಂದರ್ಭದಲ್ಲಿ 108 ಗೆ ಕರೆ ಮಾಡಿ) ಮತ್ತು ANM ಗೆ ತಿಳಿಸಿ.',
  mr: 'हे धोक्याचे लक्षण असू शकते. थांबू नका — आत्ताच जवळच्या रुग्णालयात न्या (आणीबाणीत 108 ला कॉल करा) आणि ANM ला कळवा.',
  te: 'ఇది ప్రమాద సంకేతం కావచ్చు. ఆగవద్దు — ఇప్పుడే దగ్గరి ఆసుపత్రికి తీసుకెళ్లండి (అత్యవసరంలో 108 కి కాల్ చేయండి) మరియు ANM కి చెప్పండి.',
};

export const NOT_FOUND_TEXT: Record<Lang, string> = {
  en: "I could not find this in the approved guidance on this phone. Please ask your ANM or the medical officer.",
  hi: 'यह जानकारी इस फ़ोन की स्वीकृत गाइड में नहीं मिली। कृपया अपनी ANM या डॉक्टर से पूछें।',
  kn: 'ಈ ಫೋನ್‌ನಲ್ಲಿರುವ ಅನುಮೋದಿತ ಮಾರ್ಗದರ್ಶನದಲ್ಲಿ ಇದು ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ANM ಅಥವಾ ವೈದ್ಯರನ್ನು ಕೇಳಿ.',
  mr: 'या फोनवरील मान्य मार्गदर्शनात हे सापडले नाही. कृपया तुमच्या ANM किंवा डॉक्टरांना विचारा.',
  te: 'ఈ ఫోన్‌లోని ఆమోదిత మార్గదర్శకాలలో ఇది దొరకలేదు. దయచేసి మీ ANM లేదా డాక్టర్‌ను అడగండి.',
};

export const NO_PRESCRIBE_TEXT: Record<Lang, string> = {
  en: 'Vaani cannot decide medicines or doses. The ANM or medical officer must prescribe.',
  hi: 'वाणी दवा या खुराक तय नहीं कर सकती। दवा ANM या डॉक्टर ही लिखेंगे।',
  kn: 'ವಾಣಿ ಔಷಧಿ ಅಥವಾ ಪ್ರಮಾಣವನ್ನು ನಿರ್ಧರಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ANM ಅಥವಾ ವೈದ್ಯರು ಸೂಚಿಸಬೇಕು.',
  mr: 'वाणी औषध किंवा डोस ठरवू शकत नाही. ANM किंवा डॉक्टरच औषध लिहून देतील.',
  te: 'వాణి మందులు లేదా మోతాదు నిర్ణయించలేదు. ANM లేదా డాక్టర్ సూచించాలి.',
};
