import { FileUp, Plus } from 'lucide-react';
import { useEffect, useState } from 'react';
import { cx } from '../../components/ui';
import { ApiError, get, patch, post, request, type User, type Village } from '../api';
import { getPosition } from '../device';
import { toast, useStore } from '../store';
import { ago, Card, Empty, Field, Modal, Notice, Page, Spinner } from '../ui/kit';

const msg = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

export default function Admin() {
  const [tab, setTab] = useState<'users' | 'villages' | 'facilities' | 'documents'>('users');
  return (
    <Page title="Administration" sub="Roles, villages, verified facilities and guideline documents. Every change is recorded in the audit log.">
      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {(['users', 'villages', 'facilities', 'documents'] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? 'btn-primary' : 'btn-ghost'} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>
        ))}
      </div>
      {tab === 'users' ? <Users /> : tab === 'villages' ? <Villages /> : tab === 'facilities' ? <Facilities /> : <Documents />}
    </Page>
  );
}

function Users() {
  const me = useStore((s) => s.user);
  const [users, setUsers] = useState<User[] | null>(null);
  const [villages, setVillages] = useState<Village[]>([]);
  const [edit, setEdit] = useState<User | null>(null);
  const [invite, setInvite] = useState(false);
  const load = () => {
    get<User[]>('/api/admin/users').then(setUsers, (e) => toast(msg(e), 'error'));
    get<Village[]>('/api/admin/villages').then(setVillages, () => undefined);
  };
  useEffect(load, []);
  if (!users) return <Spinner />;
  const sorted = [...users].sort((a, b) => (a.status === 'pending' ? -1 : 0) - (b.status === 'pending' ? -1 : 0));
  return (
    <Card title={`People (${users.length})`} aside={<button className="btn-primary" onClick={() => setInvite(true)}><Plus size={16} /> Add by phone</button>}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[620px] text-left text-cap">
          <thead><tr className="text-ink-mute"><th className="py-1">Name</th><th>Phone</th><th>Role</th><th>Status</th><th>Villages</th><th /></tr></thead>
          <tbody>{sorted.map((u) => (
            <tr key={u.id} className={cx('border-t border-rule', u.status === 'pending' && 'bg-amber-pale/50')}>
              <td className="py-2 font-bold">{u.name ?? '—'}</td><td>{u.phone_masked}</td><td>{u.role ?? <i>none</i>}</td><td>{u.status}</td>
              <td>{u.villages.map((v) => v.name).join(', ') || '—'}</td>
              <td><button className="btn-ghost !min-h-[34px]" onClick={() => setEdit(u)}>{u.status === 'pending' ? 'Approve…' : 'Edit'}</button></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      {edit && <EditUser u={edit} me={me!} villages={villages} anms={users.filter((x) => x.role === 'anm')} onClose={() => (setEdit(null), load())} />}
      <InviteUser open={invite} onClose={() => (setInvite(false), load())} />
    </Card>
  );
}

function EditUser({ u, me, villages, anms, onClose }: { u: User; me: User; villages: Village[]; anms: User[]; onClose: () => void }) {
  const [role, setRole] = useState(u.role ?? '');
  const [status, setStatus] = useState(u.status === 'pending' ? 'active' : u.status);
  const [name, setName] = useState(u.name ?? '');
  const [vids, setVids] = useState<string[]>(u.villages.map((v) => v.id));
  const [sup, setSup] = useState(u.supervisor_id ?? '');
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    try {
      await patch(`/api/admin/users/${u.id}`, { role: role || null, status, name: name || null, village_ids: vids, ...(role === 'asha' && sup ? { supervisor_id: sup } : {}) });
      toast('Saved.', 'ok');
      onClose();
    } catch (e) {
      setErr(msg(e));
    }
  }
  return (
    <Modal open onClose={onClose} title={`${u.name ?? u.phone_masked}`}>
      <div className="space-y-3">
        <Field label="Name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Role"><select className="input" value={role} onChange={(e) => setRole(e.target.value)} disabled={u.id === me.id}><option value="">— choose —</option><option value="asha">ASHA</option><option value="anm">ANM</option><option value="admin">Administrator</option></select></Field>
        <Field label="Status"><select className="input" value={status} onChange={(e) => setStatus(e.target.value as any)} disabled={u.id === me.id}><option value="active">Active</option><option value="disabled">Disabled</option></select></Field>
        {role === 'asha' && anms.length > 0 && <Field label="Supervising ANM"><select className="input" value={sup} onChange={(e) => setSup(e.target.value)}><option value="">ANMs of the same villages</option>{anms.map((a) => <option key={a.id} value={a.id}>{a.name ?? a.phone_masked}</option>)}</select></Field>}
        {role !== 'admin' && (
          <fieldset>
            <legend className="field-label">Villages</legend>
            {villages.length === 0 ? <p className="text-cap text-ink-mute">Create villages first.</p> : (
              <div className="mt-1 max-h-48 space-y-1 overflow-y-auto">{villages.map((v) => (
                <label key={v.id} className="flex items-center gap-2"><input type="checkbox" className="h-5 w-5" checked={vids.includes(v.id)} onChange={(e) => setVids(e.target.checked ? [...vids, v.id] : vids.filter((x) => x !== v.id))} />{v.name}, {v.district}, {v.state}</label>
              ))}</div>
            )}
          </fieldset>
        )}
        {err && <Notice tone="error">{err}</Notice>}
        <button className="btn-primary w-full" disabled={!role} onClick={save}>Save</button>
      </div>
    </Modal>
  );
}

function InviteUser({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [role, setRole] = useState('asha');
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    try {
      await post('/api/admin/users', { phone, name, role });
      toast('Added. They can sign in with this number; assign villages next.', 'ok', 5000);
      setPhone(''); setName('');
      onClose();
    } catch (e) {
      setErr(msg(e));
    }
  }
  return (
    <Modal open={open} onClose={onClose} title="Add a person by phone">
      <div className="space-y-3">
        <Field label="Mobile (+91)"><input className="input" inputMode="numeric" maxLength={10} value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, ''))} /></Field>
        <Field label="Name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Field label="Role"><select className="input" value={role} onChange={(e) => setRole(e.target.value)}><option value="asha">ASHA</option><option value="anm">ANM</option><option value="admin">Administrator</option></select></Field>
        {err && <Notice tone="error">{err}</Notice>}
        <button className="btn-primary w-full" disabled={!/^[6-9]\d{9}$/.test(phone) || name.length < 2} onClick={save}>Add</button>
      </div>
    </Modal>
  );
}

function Villages() {
  const [list, setList] = useState<Village[] | null>(null);
  const [f, setF] = useState({ name: '', block: '', district: '', state: '', lat: '', lng: '' });
  const load = () => get<Village[]>('/api/admin/villages').then(setList, (e) => toast(msg(e), 'error'));
  useEffect(() => void load(), []);
  async function add() {
    try {
      await post('/api/admin/villages', { name: f.name, block: f.block || null, district: f.district, state: f.state, lat: f.lat ? +f.lat : null, lng: f.lng ? +f.lng : null });
      setF({ name: '', block: '', district: '', state: '', lat: '', lng: '' });
      void load();
    } catch (e) {
      toast(msg(e), 'error');
    }
  }
  async function here() {
    try {
      const p = await getPosition();
      setF({ ...f, lat: p.lat.toFixed(6), lng: p.lng.toFixed(6) });
    } catch (e: any) {
      toast(e.message, 'warn');
    }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
      <Card title="Villages">
        {!list ? <Spinner /> : list.length === 0 ? <Empty>No villages yet. Any village in India can be added.</Empty> : (
          <ul className="divide-y divide-rule text-cap">{list.map((v) => <li key={v.id} className="py-2"><b>{v.name}</b> · {[v.block, v.district, v.state].filter(Boolean).join(', ')}{v.lat != null ? ` · ${v.lat.toFixed(4)}, ${v.lng!.toFixed(4)}` : ''}</li>)}</ul>
        )}
      </Card>
      <Card title="Add village">
        <div className="space-y-2">
          {(['name', 'block', 'district', 'state'] as const).map((k) => <Field key={k} label={k[0].toUpperCase() + k.slice(1) + (k === 'block' ? ' (optional)' : '')}><input className="input" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
          <div className="grid grid-cols-2 gap-2">
            <Field label="Centre latitude (optional)"><input className="input" value={f.lat} onChange={(e) => setF({ ...f, lat: e.target.value })} /></Field>
            <Field label="Longitude"><input className="input" value={f.lng} onChange={(e) => setF({ ...f, lng: e.target.value })} /></Field>
          </div>
          <button className="btn-ghost w-full" onClick={here}>I am in the village: use GPS</button>
          <button className="btn-primary w-full" disabled={f.name.length < 2 || f.district.length < 2 || f.state.length < 2} onClick={add}>Add village</button>
        </div>
      </Card>
    </div>
  );
}

interface Fac { id: string; name: string; kind: string; lat: number; lng: number; source: string; verified: boolean; phone: string | null; notes: string | null }
function Facilities() {
  const [list, setList] = useState<Fac[] | null>(null);
  const [q, setQ] = useState('');
  const [f, setF] = useState({ name: '', kind: 'phc', lat: '', lng: '', phone: '', notes: '' });
  const load = () => get<Fac[]>('/api/admin/facilities', { q }).then(setList, (e) => toast(msg(e), 'error'));
  useEffect(() => void load(), [q]);
  async function add() {
    try {
      await post('/api/admin/facilities', { name: f.name, kind: f.kind, lat: +f.lat, lng: +f.lng, phone: f.phone || null, notes: f.notes || null });
      setF({ name: '', kind: 'phc', lat: '', lng: '', phone: '', notes: '' });
      void load();
    } catch (e) {
      toast(msg(e), 'error');
    }
  }
  async function verify(x: Fac, v: boolean) {
    try {
      await patch(`/api/admin/facilities/${x.id}`, { verified: v });
      void load();
    } catch (e) {
      toast(msg(e), 'error');
    }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
      <Card title="Facilities" aside={<input className="input !w-48" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search facilities" />}>
        <p className="mb-2 text-cap text-ink-mute">OpenStreetMap facilities appear here after someone searches near them. Verify only what you have confirmed (name, location, that it is operating).</p>
        {!list ? <Spinner /> : list.length === 0 ? <Empty>None yet.</Empty> : (
          <ul className="divide-y divide-rule text-cap">{list.map((x) => (
            <li key={x.id} className="flex items-center justify-between gap-2 py-2">
              <span><b>{x.name}</b> · {x.kind} · {x.source}{x.phone ? ` · ${x.phone}` : ''}</span>
              <button className={x.verified ? 'btn-ghost !min-h-[34px]' : 'btn-accent !min-h-[34px]'} onClick={() => verify(x, !x.verified)}>{x.verified ? 'Unverify' : 'Verify'}</button>
            </li>
          ))}</ul>
        )}
      </Card>
      <Card title="Add a verified facility">
        <div className="space-y-2">
          <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Type"><select className="input" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{['sub_centre', 'phc', 'chc', 'district_hospital', 'hospital', 'clinic', 'anganwadi', 'other'].map((k) => <option key={k}>{k}</option>)}</select></Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Latitude"><input className="input" value={f.lat} onChange={(e) => setF({ ...f, lat: e.target.value })} /></Field>
            <Field label="Longitude"><input className="input" value={f.lng} onChange={(e) => setF({ ...f, lng: e.target.value })} /></Field>
          </div>
          <Field label="Phone (optional)"><input className="input" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></Field>
          <Field label="Services / notes (only what you verified)"><textarea className="input py-2" rows={2} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
          <button className="btn-primary w-full" disabled={f.name.length < 2 || !f.lat || !f.lng || isNaN(+f.lat) || isNaN(+f.lng)} onClick={add}>Add</button>
        </div>
      </Card>
    </div>
  );
}

interface Doc { id: string; title: string; publisher: string | null; version: string | null; kind: string; pages: number | null; chunks: number; embedded_chunks: number; added: string; source_url: string | null }
function Documents() {
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [m, setM] = useState({ title: '', publisher: '', version: '', source_url: '', programmes: '' });
  const [busy, setBusy] = useState(false);
  const load = () => get<Doc[]>('/api/rag/documents').then(setDocs, (e) => toast(msg(e), 'error'));
  useEffect(() => void load(), []);
  async function upload() {
    if (!file) return;
    setBusy(true);
    const fd = new FormData();
    fd.append('file', file);
    Object.entries(m).forEach(([k, v]) => fd.append(k, v));
    try {
      await request('POST', '/api/rag/documents', undefined, { form: fd, timeoutMs: 300000 });
      toast('Document added to the guideline index.', 'ok');
      setFile(null);
      void load();
    } catch (e) {
      toast(msg(e), 'error', 6000);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_380px]">
      <Card title="Guideline documents">
        {!docs ? <Spinner /> : docs.length === 0 ? <Empty>No documents indexed. Run <code>python -m app.cli ingest</code> on the server or upload a PDF.</Empty> : (
          <ul className="divide-y divide-rule text-cap">{docs.map((d) => (
            <li key={d.id} className="py-2"><b>{d.title}</b> · {d.publisher}{d.version ? ` · v${d.version}` : ''} · {d.kind}{d.pages ? ` · ${d.pages} pages` : ''}
              <span className="block text-ink-mute">{d.chunks} passages, {d.embedded_chunks} with vector embeddings{d.embedded_chunks < d.chunks ? ' (others found by keyword search only)' : ''} · added {ago(d.added)}</span></li>
          ))}</ul>
        )}
      </Card>
      <Card title="Add an official PDF">
        <div className="space-y-2">
          <input type="file" accept="application/pdf" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-label="PDF file" />
          {(['title', 'publisher', 'version', 'source_url'] as const).map((k) => <Field key={k} label={k.replace('_', ' ')}><input className="input" value={m[k]} onChange={(e) => setM({ ...m, [k]: e.target.value })} /></Field>)}
          <Field label="Programmes (ANC,PNC_IMM,NCD)"><input className="input" value={m.programmes} onChange={(e) => setM({ ...m, programmes: e.target.value })} /></Field>
          <p className="text-[0.8125rem] text-ink-mute">Only upload documents you are allowed to use. Scanned PDFs need OCR first.</p>
          <button className="btn-primary w-full" disabled={!file || !m.title || !m.publisher || busy} onClick={upload}><FileUp size={18} /> {busy ? 'Indexing…' : 'Upload and index'}</button>
        </div>
      </Card>
    </div>
  );
}
