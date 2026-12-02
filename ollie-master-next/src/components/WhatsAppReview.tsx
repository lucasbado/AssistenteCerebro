import { useEffect, useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { openUrl } from '@tauri-apps/plugin-opener';
import { whatsappDraftUrl, type WhatsAppDraft } from '../whatsappDraft';

type Account = 'padrao' | 'pessoal' | 'business';

async function openAccount(conta: Account, draft?: WhatsAppDraft) {
  if (conta === 'padrao') return openUrl(draft ? whatsappDraftUrl(draft) : 'https://web.whatsapp.com/');
  await invoke('execute_desktop_request', { comando: 'abrir_conta_whatsapp',
    parametro: JSON.stringify({ conta, ...(draft ? { numero: draft.numero, texto: draft.texto } : {}) }) });
}

export default function WhatsAppReview({ drafts, remove }: {
  drafts: WhatsAppDraft[];
  remove: (id: string) => void;
}) {
  const [account, setAccount] = useState<Account>(() => {
    const saved = localStorage.getItem('ollie.whatsapp.account');
    return saved === 'pessoal' || saved === 'business' ? saved : 'padrao';
  });
  const [callMode, setCallMode] = useState(() => {
    const saved = localStorage.getItem('ollie.whatsapp.callMode');
    return ['perguntar', 'recados', 'avisar'].includes(saved || '') ? saved! : 'perguntar';
  });
  const [feedback, setFeedback] = useState('');
  const [opening, setOpening] = useState(false);
  const [secretaria, setSecretaria] = useState<{rodando: boolean; config?: {modo?: string; conta?: string}; motor?: {login?: string; ligacao?: {id: number; nome: string; estado: string}} | null; recados?: string[]} | null>(null);
  const [secretariaError, setSecretariaError] = useState('');
  async function callSecretary(acao: string, data: Record<string, unknown> = {}) {
    setSecretariaError('');
    try {
      const raw = await invoke<string>('execute_desktop_request', { comando: 'secretaria_chamada',
        parametro: JSON.stringify({ acao, conta: account === 'business' ? 'business' : 'pessoal',
          modo: callMode === 'recados' ? 'sempre' : callMode === 'avisar' ? 'so_avisar' : 'perguntar', ...data }) });
      const result = JSON.parse(raw);
      if (result.erro || result.motor?.erro) setSecretariaError(result.erro || result.motor.erro);
      if (acao === 'estado') setSecretaria(result);
      else {
        const status = await invoke<string>('execute_desktop_request', { comando: 'secretaria_chamada',
          parametro: JSON.stringify({ acao: 'estado' }) });
        setSecretaria(JSON.parse(status));
      }
    } catch (error) { setSecretariaError(String(error)); }
  }
  useEffect(() => {
    void callSecretary('estado');
    const timer = window.setInterval(() => void callSecretary('estado'), 5000);
    return () => window.clearInterval(timer);
  }, []);
  return <section className="agenda-panel" aria-label="Rascunhos do WhatsApp">
    <h2>WhatsApp</h2>
    <label className="field-label" htmlFor="whatsapp-account">Conta para conversas e chamadas</label>
    <select id="whatsapp-account" value={account} onChange={event => {
      const next = event.target.value as Account;
      setAccount(next); localStorage.setItem('ollie.whatsapp.account', next); setFeedback('');
    }}>
      <option value="padrao">Sessão atual do navegador</option>
      <option value="pessoal">WhatsApp pessoal</option>
      <option value="business">WhatsApp Business</option>
    </select>
    <p>{account === 'padrao' ? 'Use a conta já conectada no navegador padrão.' :
      account === 'pessoal' ? 'Para conversas particulares. No primeiro acesso, vincule seu celular pelo QR do WhatsApp.' :
        'Para o número de atendimento da empresa. No primeiro acesso, vincule o WhatsApp Business pelo QR.'}</p>
    <button className="button" disabled={opening} onClick={async () => {
      setOpening(true);
      try { await openAccount(account); setFeedback('Atenda as chamadas na janela do WhatsApp.'); }
      catch { setFeedback('Falha ao abrir o WhatsApp. Os perfis separados usam o Microsoft Edge.'); }
      finally { setOpening(false); }
    }}>Abrir WhatsApp</button>
    <p role="status">{feedback}</p>
    <h3>Secretária de ligações</h3>
    <label className="field-label" htmlFor="whatsapp-call-mode">Quando alguém ligar</label>
    <select id="whatsapp-call-mode" value={callMode} onChange={event => {
      setCallMode(event.target.value);
      localStorage.setItem('ollie.whatsapp.callMode', event.target.value);
      void callSecretary('salvar', { modo: event.target.value === 'recados' ? 'sempre' :
        event.target.value === 'avisar' ? 'so_avisar' : 'perguntar' });
    }}>
      <option value="perguntar">Perguntar antes de atender</option>
      <option value="recados">Atender automaticamente e anotar recados</option>
      <option value="avisar">Somente avisar</option>
    </select>
    <p>{secretaria?.rodando ? secretaria.motor?.login === 'qr'
      ? 'Aguardando vínculo pelo QR. Abra a janela da secretária e escaneie com o celular.'
      : `Motor ativo · ${secretaria.motor?.login || 'conectando'}` : 'Secretária desligada'}</p>
    <button className="button" onClick={() => void callSecretary(secretaria?.rodando ? 'parar' : 'iniciar')}>
      {secretaria?.rodando ? 'Desligar secretária' : 'Ligar secretária'}
    </button>
    {secretaria?.rodando && <button className="button" onClick={() => void callSecretary('mostrar')}>Mostrar WhatsApp da secretária</button>}
    {secretaria?.recados?.length ? <><h4>Recados recentes</h4><ul>{secretaria.recados.map((recado, index) => <li key={index}>{recado}</li>)}</ul></> : null}
    {secretaria?.motor?.ligacao && <p>Ligação de {secretaria.motor.ligacao.nome} · {secretaria.motor.ligacao.estado}
      <button className="button" onClick={() => void callSecretary('decidir', {id: secretaria.motor?.ligacao?.id, decisao: 'atender'})}>Ollie atende</button>
      <button className="button" onClick={() => void callSecretary('decidir', {id: secretaria.motor?.ligacao?.id, decisao: 'eu_atendo'})}>Eu atendo</button>
      <button className="button" onClick={() => void callSecretary('decidir', {id: secretaria.motor?.ligacao?.id, decisao: 'recusar'})}>Recusar</button>
    </p>}
    {secretariaError && <p role="alert">{secretariaError}</p>}
    {drafts.length > 0 && <><h3>Rascunhos</h3>
    <p>Confira o número e o texto. O botão abre a conversa com a mensagem preenchida. Envie pelo WhatsApp.</p></>}
    <div className="message-review-list">
      {drafts.map(draft => <DraftReview key={draft.id} draft={draft} remove={remove} account={account} />)}
    </div>
  </section>;
}

function DraftReview({ draft, remove, account }: { draft: WhatsAppDraft; account: Account; remove: (id: string) => void }) {
  const [opening, setOpening] = useState(false);
  const [feedback, setFeedback] = useState('');

  async function open() {
    setOpening(true);
    setFeedback('');
    try {
      await openAccount(account, draft);
      setFeedback('Pedi para abrir a conversa. Confira o destinatário no WhatsApp.');
    } catch {
      setFeedback('Não consegui abrir a conversa. Você pode copiar o texto e abrir o WhatsApp.');
    } finally {
      setOpening(false);
    }
  }

  return <article className="agenda-card message-review-card">
    <h3>+{draft.numero}</h3>
    <blockquote>{draft.texto}</blockquote>
    <div className="agenda-actions">
      <button className="button button-primary" disabled={opening} onClick={() => void open()}>Abrir no WhatsApp</button>
      <button className="button" disabled={opening} onClick={() => remove(draft.id)}>Retirar da revisão</button>
    </div>
    <p role="status">{feedback}</p>
  </article>;
}
