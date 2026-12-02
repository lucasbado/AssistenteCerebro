import { useEffect, useRef, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { Watch } from 'lucide-react';

type State = { ready: boolean; code?: string; expires_in: number; paired: boolean; host?: string };

export default function WatchPairingPanel() {
  const [state, setState] = useState<State | null>(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const version = useRef(0);
  useEffect(() => {
    if (!code) return;
    let disposed = false;
    const timer = setInterval(async () => {
      const current = version.current;
      try {
        const next = await invoke<State>('watch_pairing', { action: 'status' });
        if (!disposed && current === version.current) {
          setState(next);
          if (!next.ready || next.paired || next.expires_in <= 0) setCode('');
        }
      } catch { if (!disposed) setError('Não consegui conferir a conexão. Tente novamente.'); }
    }, 2000);
    return () => { disposed = true; clearInterval(timer); };
  }, [code]);
  const change = async (action: 'start' | 'cancel') => {
    version.current++;
    setBusy(true); setError('');
    try {
      const next = await invoke<State>('watch_pairing', { action });
      setState(next); setCode(next.code ?? '');
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  };
  return <section className="desktop-panel quick-actions">
    <div className="panel-heading"><Watch size={18} /><h2>Relógio</h2></div>
    <p className="help-text">Controle as janelas pela rede local. No relógio, abra Arrastar → Conexão Wi-Fi e digite o código.</p>
    {code && <div role="status" aria-live="polite"><p className="field-label">Código de pareamento</p>
      <strong style={{ fontSize: 36, letterSpacing: '0.22em', fontVariantNumeric: 'tabular-nums' }}>{code}</strong>
      <p className="help-text">Expira em {state?.expires_in ?? 0} segundos. Use apenas no seu relógio.</p></div>}
    {!code && state?.paired && <p role="status">Relógio pareado. Pode ativar o controle.</p>}
    {!code && state && !state.paired && <p className="help-text">{state.ready ? 'Gere um código para parear.' : 'A ponte está desligada. Gere um código para iniciá-la.'}</p>}
    {error && <p role="alert" className="help-text">{error}</p>}
    <div className="panel-actions"><button className="button" disabled={busy} onClick={() => change('start')}>{busy ? 'Aguarde…' : code ? 'Gerar outro código' : 'Parear relógio'}</button>
      {code && <button className="button button-subtle" disabled={busy} onClick={() => change('cancel')}>Cancelar</button>}</div>
    <p className="help-text">Mantenha o PC e o relógio na mesma rede. Não precisa de depuração.</p>
  </section>;
}
