import { LocateFixed, MapPin, Search, UserPlus } from 'lucide-react';
import { useState } from 'react';
import type { Household, Patient } from '../api';
import { getPosition, LocationError } from '../device';
import { L } from '../i18n';
import { uuid } from '../local';
import { enqueue, flush, go, retryOp, toast, useStore, villageName, type Position } from '../store';
import { local } from '../local';
import { Card, Empty, Field, Modal, Notice, Page } from '../ui/kit';

export default function People() {
  const { patients, households, lang, user } = useStore();
  const [q, setQ] = useState('');
  const [village, setVillage] = useState('');
  const [open, setOpen] = useState(false);
  const qq = q.trim().toLowerCase();
  const list = patients.filter((p) => (!village || p.village_id === village) && (!qq || p.name.toLowerCase().includes(qq) || p.aliases.some((a) => a.toLowerCase().includes(qq))));
  const byHh = new Map<string, Patient[]>();
  list.forEach((p) => byHh.set(p.household_id, [...(byHh.get(p.household_id) ?? []), p]));
  const villages = user?.role === 'admin' ? useStore.getState().villages : user?.villages ?? [];

  return (
    <Page title={L(lang, 'people')} sub={`${patients.length} people · ${households.length} households`}
      actions={user?.role !== 'admin' && <button className="btn-primary" onClick={() => setOpen(true)}><UserPlus size={18} /> {L(lang, 'add_family')}</button>}>
      <div className="mb-3 flex flex-wrap gap-2">
        <div className="relative min-w-0 flex-1 basis-[200px]">
          <Search className="absolute left-3 top-3 text-ink-mute" size={18} aria-hidden />
          <input className="input pl-10" placeholder={L(lang, 'search')} value={q} onChange={(e) => setQ(e.target.value)} aria-label={L(lang, 'search')} />
        </div>
        <select className="input !w-auto max-w-full" value={village} onChange={(e) => setVillage(e.target.value)} aria-label="Village">
          <option value="">All villages</option>
          {villages.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
        </select>
      </div>
      {list.length === 0 ? <Empty>No one found.</Empty> : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {[...byHh.entries()].map(([hid, members]) => {
            const h = households.find((x) => x.id === hid);
            return (
              <Card key={hid} className="min-w-0 !p-3">
                <div className="mb-1 flex items-center justify-between gap-2 text-cap text-ink-mute">
                  <span className="min-w-0 truncate">{h ? `House ${h.house_no ?? '—'} · ${h.head_name}` : 'Household'} · {villageName(members[0].village_id)}</span>
                  {h?.location ? <MapPin size={15} className="shrink-0 text-ok" aria-label="Location saved" /> : <MapPin size={15} className="shrink-0 text-ink-mute opacity-40" aria-label="No location" />}
                </div>
                {members.map((p) => (
                  <button key={p.id} className="flex w-full items-center justify-between gap-2 rounded-lg px-1 py-2 text-left hover:bg-wash" onClick={() => go('person', p.id)}>
                    <span className="min-w-0">
                      <span className="block truncate font-bold">{p.name}</span>
                      <span className="block text-cap text-ink-mute">{[p.birth_year && `${new Date().getFullYear() - p.birth_year} y`, p.relation, p.programmes.join(', ')].filter(Boolean).join(' · ')}</span>
                    </span>
                    {p.is_synthetic && <span className="pill bg-wash text-ink-mute">synthetic</span>}
                  </button>
                ))}
              </Card>
            );
          })}
        </div>
      )}
      <Register open={open} onClose={() => setOpen(false)} />
    </Page>
  );
}

export function Register({ open, onClose, programme }: { open: boolean; onClose: () => void; programme?: string }) {
  const { user, households, lang } = useStore();
  const villages = user?.villages ?? [];
  const [villageId, setVillageId] = useState(villages[0]?.id ?? '');
  const [mode, setMode] = useState<'new' | 'existing'>('new');
  const [hhId, setHhId] = useState('');
  const [head, setHead] = useState('');
  const [houseNo, setHouseNo] = useState('');
  const [address, setAddress] = useState('');
  const [pos, setPos] = useState<Position | null>(null);
  const [name, setName] = useState('');
  const [aliases, setAliases] = useState('');
  const [sex, setSex] = useState('F');
  const [birthYear, setBirthYear] = useState('');
  const [relation, setRelation] = useState('');
  const [phone, setPhone] = useState('');
  const [progs, setProgs] = useState<string[]>(programme && programme !== 'FAMILY' ? [programme] : []);
  const [lmp, setLmp] = useState('');
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dup, setDup] = useState<{ opId: string; existing: Patient } | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const valid = villageId && name.trim().length >= 2 && consent && (mode === 'existing' ? !!hhId : head.trim().length >= 2) && (!phone || /^[6-9]\d{9}$/.test(phone));

  async function gps() {
    try {
      setPos(await getPosition());
    } catch (e) {
      toast(e instanceof LocationError ? e.message : String(e), 'warn', 6000);
    }
  }

  async function submit() {
    setBusy(true);
    setErr(null);
    const hcu = uuid();
    if (mode === 'new') {
      await enqueue('household.create', {
        client_uuid: hcu, village_id: villageId, head_name: head.trim(), house_no: houseNo || null, address: address || null,
        location: pos ? { lat: pos.lat, lng: pos.lng, accuracy_m: pos.accuracy_m, captured_at: pos.at, source: 'gps' } : null,
      }, `Household · ${head}`);
    }
    const op = await enqueue('patient.create', {
      client_uuid: uuid(), ...(mode === 'new' ? { household_client_uuid: hcu } : { household_id: hhId }), name: name.trim(),
      aliases: aliases.split(',').map((a) => a.trim()).filter(Boolean).slice(0, 6), sex, birth_year: birthYear ? +birthYear : null, relation: relation || null,
      phone: phone || null, programmes: progs, lmp_date: progs.includes('ANC') && lmp ? lmp : null, consent_care_records: true,
    }, `Person · ${name}`);
    await finish(op.op_id);
  }

  async function finish(opId: string) {
    const res = navigator.onLine ? (await flush()).find((r) => r.op_id === opId) : undefined;
    setBusy(false);
    if (!res) {
      toast(L(lang, 'saved_queue'), 'info', 5000);
      return close();
    }
    if (res.status === 'applied' || res.status === 'duplicate') {
      toast(`${name} registered.`, 'ok');
      return close();
    }
    if (res.status === 'conflict' && res.error?.existing) return setDup({ opId, existing: res.error.existing });
    setErr(typeof res.error === 'string' ? res.error : res.error?.message ?? 'Rejected by the server');
  }

  async function registerAnyway() {
    const op = (await local.outbox()).find((o) => o.op_id === dup!.opId)!;
    setDup(null);
    setBusy(true);
    await local.putOp({ ...op, payload: { ...op.payload, allow_duplicate: true } });
    await retryOp({ ...op, payload: { ...op.payload, allow_duplicate: true } });
    await finish(op.op_id);
  }

  function close() {
    setName(''); setAliases(''); setBirthYear(''); setRelation(''); setPhone(''); setProgs(programme && programme !== 'FAMILY' ? [programme] : []); setLmp(''); setConsent(false); setHead(''); setHouseNo(''); setAddress(''); setPos(null); setDup(null); setErr(null);
    onClose();
  }

  const hhs = households.filter((h) => h.village_id === villageId);
  return (
    <Modal open={open} onClose={close} title={L(lang, 'add_family')} wide>
      {villages.length === 0 ? <Notice tone="warn">You have no villages assigned yet. Ask your administrator.</Notice> : (
        <div className="space-y-3">
          <Field label="Village">
            <select className="input" value={villageId} onChange={(e) => setVillageId(e.target.value)}>{villages.map((v) => <option key={v.id} value={v.id}>{v.name}, {v.district}</option>)}</select>
          </Field>
          <div className="flex gap-2">
            <button className={mode === 'new' ? 'btn-primary' : 'btn-ghost'} onClick={() => setMode('new')}>New household</button>
            <button className={mode === 'existing' ? 'btn-primary' : 'btn-ghost'} onClick={() => setMode('existing')} disabled={hhs.length === 0}>Existing household</button>
          </div>
          {mode === 'existing' ? (
            <Field label="Household">
              <select className="input" value={hhId} onChange={(e) => setHhId(e.target.value)}><option value="">Choose…</option>{hhs.map((h: Household) => <option key={h.id} value={h.id}>{h.head_name}{h.house_no ? ` · ${h.house_no}` : ''}</option>)}</select>
            </Field>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Head of household"><input className="input" value={head} onChange={(e) => setHead(e.target.value)} /></Field>
              <Field label="House number (optional)"><input className="input" value={houseNo} onChange={(e) => setHouseNo(e.target.value)} /></Field>
              <Field label="Address / landmark (optional)"><input className="input" value={address} onChange={(e) => setAddress(e.target.value)} /></Field>
              <div>
                <span className="field-label">House location</span>
                <button type="button" className="btn-ghost mt-1 w-full" onClick={gps}><LocateFixed size={18} /> {pos ? `±${pos.accuracy_m} m — retake` : 'I am at the house: use GPS'}</button>
                {pos && pos.accuracy_m && pos.accuracy_m > 50 && <p className="mt-1 text-cap text-amber">Accuracy is low (±{pos.accuracy_m} m). Step outside and retake if you can.</p>}
              </div>
            </div>
          )}
          <hr className="border-rule" />
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Full name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <Field label="Other names people use (comma separated)"><input className="input" value={aliases} onChange={(e) => setAliases(e.target.value)} /></Field>
            <Field label="Sex"><select className="input" value={sex} onChange={(e) => setSex(e.target.value)}><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></select></Field>
            <Field label="Year of birth"><input className="input" inputMode="numeric" maxLength={4} value={birthYear} onChange={(e) => setBirthYear(e.target.value.replace(/\D/g, ''))} /></Field>
            <Field label="Relation to head"><input className="input" value={relation} onChange={(e) => setRelation(e.target.value)} /></Field>
            <Field label="Mobile (optional, stored encrypted)"><input className="input" inputMode="numeric" maxLength={10} value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, ''))} /></Field>
          </div>
          <fieldset>
            <legend className="field-label">Programmes</legend>
            <div className="mt-1 flex flex-wrap gap-3">
              {[['ANC', 'Pregnancy (ANC)'], ['PNC_IMM', 'Newborn / immunisation'], ['NCD', 'NCD screening']].map(([id, l]) => (
                <label key={id} className="flex items-center gap-2"><input type="checkbox" className="h-5 w-5" checked={progs.includes(id)} onChange={(e) => setProgs(e.target.checked ? [...progs, id] : progs.filter((p) => p !== id))} />{l}</label>
              ))}
            </div>
          </fieldset>
          {progs.includes('ANC') && <Field label="First day of last period (LMP), if known"><input type="date" className="input" value={lmp} onChange={(e) => setLmp(e.target.value)} max={new Date().toISOString().slice(0, 10)} /></Field>}
          <label className="flex items-start gap-3 rounded-xl border border-rule bg-wash p-3">
            <input type="checkbox" className="mt-1 h-6 w-6" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>The person (or guardian) agreed that their health records are kept by the health department for their care. <b>Required.</b></span>
          </label>
          {dup && (
            <Notice tone="warn">
              {dup.existing.name} (born {dup.existing.birth_year ?? '?'}) is already registered in this village.
              <div className="mt-2 flex gap-2"><button className="btn-ghost" onClick={() => (go('person', dup.existing.id), close())}>Open existing</button><button className="btn-primary" onClick={registerAnyway}>It is a different person — register</button></div>
            </Notice>
          )}
          {err && <Notice tone="error">{err}</Notice>}
          <button className="btn-primary w-full" disabled={!valid || busy} onClick={submit}><UserPlus size={18} /> {busy ? '…' : 'Register'}</button>
        </div>
      )}
    </Modal>
  );
}
