import { useEffect, useState } from 'react';
import { BrandMark } from '../components/shell/Brand';
import { Login, Pending } from './screens/Login';
import { Shell } from './Shell';
import { boot, useStore } from './store';
import { Toasts } from './ui/kit';

export default function App() {
  const phase = useStore((s) => s.phase);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    boot().catch((e) => setErr(String(e?.message ?? e)));
  }, []);
  if (err)
    return (
      <div className="flex min-h-full flex-col items-center justify-center gap-3 p-6 text-center">
        <BrandMark size={56} />
        <p className="max-w-md">The app could not start: {err}</p>
        <button className="btn-primary" onClick={() => location.reload()}>Reload</button>
      </div>
    );
  if (phase === 'boot')
    return (
      <div className="flex min-h-full flex-col items-center justify-center gap-3" role="status">
        <BrandMark size={64} />
        <span className="font-bold text-brand">ASHA Vaani</span>
      </div>
    );
  if (phase === 'signed_out') return (<><Login /><Toasts /></>);
  if (phase === 'pending') return <Pending />;
  return <Shell />;
}
