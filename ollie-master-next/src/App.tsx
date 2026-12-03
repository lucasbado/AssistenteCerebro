import { LivingCore, coreState } from './components/LivingCore';
import './island.css';
import { useState, useEffect, useRef } from 'react';
import DesktopInterface, { type DesktopPage, type DesktopMessage, type InterventionPolicy } from './components/DesktopInterface';
import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { localDesktopRequest, type FileReadingContext } from './localDesktopRequest';
import { DesktopReplies } from './desktopReplies';
import { createLocalAiBridge, type LocalAiResult } from './localAiBridge';
import { decodeTaskActions } from './taskActions';
import { decodeMessageActions } from './messageActions';
import { readWhatsAppDraft, type WhatsAppDraft } from './whatsappDraft';
import { DesktopVoice } from './desktopVoice';
import { fileCommands, pcCommandParam, readFileResult, readSystemResult, readWindowResult, readInterfaceResult,
  readControlActionResult, windowQueries, type FileResult, type SystemResult, type WindowResult,
  type InterfaceResult, type ControlActionResult } from './pcCommands';
import { DesktopListening, type ListeningEvent, type ListeningPhase } from './desktopListening';
import { createAudioQueue, type AudioResult } from './audioControl';

async function authenticatedFetch(url: string, options: RequestInit = {}) {
  const token = await invoke<string>("get_auth_token");
  const headers = new Headers(options.headers);
  headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(url, { ...options, headers });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response;
}

function requirePolicy(data: unknown): InterventionPolicy {
  const value = data as Partial<InterventionPolicy> | null;
  if (!value || typeof value.auto_open_enabled !== 'boolean' || typeof value.min_priority_score !== 'number' ||
      !Number.isFinite(value.min_priority_score) || value.min_priority_score < 0 || value.min_priority_score > 1 ||
      !Array.isArray(value.whitelist) || !value.whitelist.every(app => typeof app === 'string') ||
      !Array.isArray(value.blacklist) || !value.blacklist.every(app => typeof app === 'string')) {
    throw new Error('Permissões inválidas recebidas do servidor.');
  }
  return { auto_open_enabled: value.auto_open_enabled, min_priority_score: value.min_priority_score,
    whitelist: value.whitelist, blacklist: value.blacklist };
}

// --- Interfaces ---
interface HardwareUpdate {
  cpu: number;
  ram: number;
  processes: any[];
  audio_state: Record<string, unknown>;
  mic_mute: number | null;
}

interface WindowUpdate {
  title: string;
  process: string;
}

export default function App() {
  const [island, setIsland] = useState(false);
  useEffect(() => {
    const subscription = listen<boolean>('desktop-island', event => setIsland(event.payload));
    return () => { void subscription.then(dispose => dispose()); };
  }, []);
  const [focusMode, setFocusMode] = useState(() => localStorage.getItem('ollie.focusMode') === 'true');
  const focusRef = useRef(focusMode);
  const toggleFocus = () => {
    const enabled = !focusRef.current;
    focusRef.current = enabled;
    setFocusMode(enabled);
    localStorage.setItem('ollie.focusMode', String(enabled));
  };
  const [page, setPage] = useState<DesktopPage>('chat');
  const [messages, setMessages] = useState<DesktopMessage[]>([]);
  const [notice, setNotice] = useState<{ text: string; kind: 'error' | 'success' } | null>(null);
  const [hardwareReady, setHardwareReady] = useState(false);
  const [mood, setMood] = useState<'idle' | 'thinking' | 'alert'>('idle');
  const [isConnected, setIsConnected] = useState(false);
  const [logs, setLogs] = useState<{t: string, m: string, c: string}[]>([]);
  const [cpu, setCpu] = useState(0);
  const [ram, setRam] = useState(0);
  const [vision, setVision] = useState({ process: "", title: "" });
  const [chatText, setChatInput] = useState("");
  const whatsappDraftsRef = useRef<WhatsAppDraft[]>([]);
  const [whatsappDrafts, setWhatsAppDrafts] = useState<WhatsAppDraft[]>([]);
  const [voiceEnabled, setVoiceEnabled] = useState(() => localStorage.getItem('ollie.desktopVoice') !== 'false');
  const voiceEnabledRef = useRef(voiceEnabled);
  voiceEnabledRef.current = voiceEnabled;
  const desktopReplies = useRef(new DesktopReplies());
  const desktopVoice = useRef<DesktopVoice | null>(null);
  if (!desktopVoice.current) desktopVoice.current = new DesktopVoice({
    fetchAudio: async (text, signal, streaming) => {
      if (socketRef.current?.readyState !== WebSocket.OPEN) throw new Error('Usando a voz local.');
      const api = await invoke<string>('get_api_url');
      return authenticatedFetch(`${api}/api/v1/voice/speak`, {
        method: 'POST', signal, headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, stream: streaming }),
      });
    },
    createMediaSource: typeof MediaSource !== 'undefined' && MediaSource.isTypeSupported('audio/mpeg')
      ? () => new MediaSource() : undefined,
    createAudio: url => new Audio(url),
    createUrl: blob => URL.createObjectURL(blob),
    revokeUrl: url => URL.revokeObjectURL(url),
    speakLocal: text => invoke('speak_response', { text }),
    stopLocal: () => invoke('stop_speech'),
    onStarted: streaming => addLog(streaming ? 'Voz neural tocando em fluxo.' : 'Voz neural tocando.', 'text-neon-cyan'),
  });
  const socketRef = useRef<WebSocket | null>(null);
  const [listeningPhase, setListeningPhase] = useState<ListeningPhase>('off');
  const [microphoneLevel, setMicrophoneLevel] = useState(0);
  const [heardText, setHeardText] = useState('');
  const [inputDevices, setInputDevices] = useState<{id: number; name: string; default: boolean}[]>([]);
  const [inputDevice, setInputDevice] = useState<number | null>(null);
  const inputDeviceRef = useRef<number | null>(null);
  const pendingVoice = useRef(new Map<string, { resolve: (text: string) => void; reject: (error: Error) => void }>());
  const listening = useRef<DesktopListening | null>(null);
  if (!listening.current) listening.current = new DesktopListening({
    newId: () => crypto.randomUUID(),
    start: (instanceId, device) => invoke('start_desktop_listening', { instanceId, device }),
    stop: instanceId => invoke('stop_desktop_listening', { instanceId }),
    control: (instanceId, action) => invoke('control_desktop_listening', { instanceId, action }),
    send: (text, signal) => sendVoiceChat(text, signal),
    speak: (text, localOnly) => voiceEnabledRef.current ? desktopVoice.current!.speak(text, localOnly) : Promise.resolve(),
    stopSpeech: () => desktopVoice.current!.stop(),
    phase: phase => setListeningPhase(phase),
    partial: setHeardText,
    level: setMicrophoneLevel,
    wake: source => { if (source === 'phrase' && focusRef.current) { void listening.current?.cancel(); return; } if (source === 'phrase') void invoke('reveal_voice_surface').catch(() => {}); setPage('chat'); addLog('Pode falar seu comando.', 'text-neon-cyan'); },
    error: message => { addLog(`Voz: ${message}`, 'text-neon-orange'); setNotice({ text: message, kind: 'error' }); },
  });

  const fileReading = useRef<FileReadingContext['current']>(null);
  function localReply(text: string): Promise<string> | null {
    const result = localDesktopRequest(text, async (comando, parametro) => {
      if (comando === 'explicacao_local') {
        const result = await invoke<LocalAiResult>('generate_local_ai', { prompt: parametro,
          system: 'Você é Ollie. Explique em português. Retorne JSON com a chave resposta, uma string. Sua única ação é responder em texto.',
          maxTokens: 600 });
        const answer = JSON.parse(result.texto)?.resposta;
        if (typeof answer !== 'string' || !answer.trim()) throw new Error('Resposta local indisponível.');
        return answer.trim().slice(0, 3800);
      }
      return invoke<string>('execute_desktop_request', { comando, parametro });
    }, new Date(), socketRef.current?.readyState !== WebSocket.OPEN, fileReading);
    if (!result) { fileReading.current = null; return null; }
    const id = crypto.randomUUID();
    appendMessage('user', text, `user-${id}`);
    return result.catch(() => 'O Windows não confirmou a execução desse pedido.').then(reply => {
      appendMessage('ollie', reply, `ollie-${id}`);
      return reply;
    });
  }

  const sendVoiceChat = (text: string, signal: AbortSignal): Promise<string | { local: string }> => {
    if (signal.aborted) return Promise.reject(new Error('Conversa cancelada.'));
    const local = localReply(text);
    if (local) return local.then(reply => ({ local: reply }));
    const socket = socketRef.current;
    if (socket?.readyState !== WebSocket.OPEN) return Promise.reject(new Error('Sem conexão com a Ollie.'));
    return new Promise((resolve, reject) => {
      const id = crypto.randomUUID();
      const cleanup = () => {
        clearTimeout(timeout); signal.removeEventListener('abort', cancel);
        pendingVoice.current.delete(id); desktopReplies.current.forget(id);
      };
      const cancel = () => { cleanup(); reject(new Error('Conversa cancelada.')); };
      const timeout = window.setTimeout(() => { cleanup(); setMood('idle'); reject(new Error('A resposta demorou. Chame a Ollie novamente.')); }, 90000);
      pendingVoice.current.set(id, {
        resolve: reply => { cleanup(); resolve(reply); },
        reject: error => { cleanup(); setMood('idle'); reject(error); },
      });
      signal.addEventListener('abort', cancel, { once: true });
      if (signal.aborted) { cancel(); return; }
      desktopReplies.current.expect(id);
      addLog(`Você: ${text}`, 'text-white');
      appendMessage('user', text, `user-${id}`);
      setMood('thinking');
      try {
        socket.send(JSON.stringify({ tipo_ws: 'CHAT_MESSAGE', texto: text, pacote: 'pc.chat', correlacao_id: id, canal: 'voz' }));
      } catch (error) { cleanup(); reject(error); }
    });
  };

  const changeListening = async (enabled: boolean, device = inputDeviceRef.current) => {
    try {
      await invoke('save_desktop_listening_preferences', { enabled, device });
      if (enabled) await listening.current!.start(device);
      else await listening.current!.stop();
    } catch (error) { addLog(`Não consegui ativar a voz: ${error}`, 'text-neon-orange'); setNotice({ text: 'Não consegui ativar a voz. Confira o microfone e tente novamente.', kind: 'error' }); }
  };
  const [policy, setPolicy] = useState<InterventionPolicy>({
    auto_open_enabled: false,
    min_priority_score: 0.85,
    whitelist: [],
    blacklist: []
  });

  const policyRef = useRef(policy);
  policyRef.current = policy;
  const reconnectRef = useRef<() => void>(() => {});
  const chatInputRef = useRef<HTMLInputElement>(null);
  const commandResultsRef = useRef(new Map<string, 'executando' | 'concluido' | 'erro'>());
  const scenarioBusyRef = useRef(false);
  const lastCommandRef = useRef<{ id: string; comando: string; status: string } | null>(null);
  const houseResultsRef = useRef(new Map<string, { entity_id: string; state: string }>());
  const desktopResultsRef = useRef(new Map<string,
    { primeiro_plano: boolean } | FileResult | SystemResult | WindowResult | InterfaceResult | ControlActionResult>());
  const audioResultsRef = useRef(new Map<string, { audio: AudioResult }>());
  const audioQueueRef = useRef(createAudioQueue(parametro => invoke<string>('execute_pc_command', { comando: 'audio_controle', parametro })));

  const [policyLoading, setPolicyLoading] = useState(true);
  const [policyError, setPolicyError] = useState('');
  const [policyBusy, setPolicyBusy] = useState(false);
  const [routinesLoading, setRoutinesLoading] = useState(true);
  const [routinesError, setRoutinesError] = useState('');
  const [routineBusy, setRoutineBusy] = useState<string | null>(null);
  const [discoveredRoutines, setDiscoveredRoutines] = useState<any[]>([]);

  const [selectedVoice, setSelectedVoice] = useState<string>('pt-BR-ThalitaMultilingualNeural');
  const [voicesList, setVoicesList] = useState<{ id: string; nome: string; genero: string; descricao: string }[]>([]);

  const fetchVoiceConfig = async () => {
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/voice/voices`);
      const data = await res.json();
      if (data.pc_config?.voice) {
        setSelectedVoice(data.pc_config.voice);
      }
      const geminiVoices = (data.gemini_voices || []).map((v: any) => ({
        id: v.id,
        nome: `${v.nome} (Gemini)`,
        genero: v.genero,
        descricao: v.descricao
      }));
      const edgeVoices = (data.edge_voices || []).map((v: any) => ({
        id: v.id,
        nome: `${v.nome} (Edge)`,
        genero: v.genero,
        descricao: v.descricao
      }));
      setVoicesList([...geminiVoices, ...edgeVoices]);
    } catch (e) {
      console.error("Erro ao buscar vozes:", e);
    }
  };

  const updateVoiceConfig = async (voice: string) => {
    setSelectedVoice(voice);
    try {
      const apiUrl = await invoke<string>("get_api_url");
      await authenticatedFetch(`${apiUrl}/api/v1/voice/config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ voice, provider: 'auto', rate: 1.0, pitch: 1.0 })
      });
      addLog(`Voz da Ollie alterada para: ${voice}`, 'text-neon-cyan');
      setNotice({ text: `Voz da Ollie alterada para ${voice}`, kind: 'success' });
    } catch (error) {
      addLog(`Erro ao atualizar voz: ${error}`, 'text-neon-orange');
    }
  };

  const fetchDiscovered = async () => {
    setRoutinesLoading(true); setRoutinesError('');
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/capabilities/discovered`);
      const data = await res.json();
      if (!Array.isArray(data) || !data.every(item => item && typeof item.nome === 'string' &&
          (item.justificativa == null || typeof item.justificativa === 'string') &&
          (item.pode_ativar == null || typeof item.pode_ativar === 'boolean') &&
          (item.problemas == null || (Array.isArray(item.problemas) && item.problemas.every((problem: unknown) => typeof problem === 'string'))))) {
        throw new Error('Resposta de rotinas inválida.');
      }
      setDiscoveredRoutines(data);
    } catch {
      setRoutinesError('Não consegui buscar as rotinas. Confira a conexão e tente novamente.');
    } finally { setRoutinesLoading(false); }
  };

  const approveRoutine = async (nome: string) => {
    if (routineBusy !== null) return;
    setRoutineBusy(nome);
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/capabilities/approve`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ nome })
      });
      const data = await res.json();
      addLog(data.message || 'Rotina ativada.', 'text-neon-cyan');
      setNotice({ text: data.message || 'Rotina ativada.', kind: 'success' });
      await fetchDiscovered();
    } catch (error) {
      addLog(`Não consegui ativar a rotina: ${error}`, 'text-red-400');
      setNotice({ text: 'Não consegui ativar a rotina. Tente novamente.', kind: 'error' });
    } finally { setRoutineBusy(null); }
  };

  const rejectRoutine = async (nome: string) => {
    if (routineBusy !== null) return;
    setRoutineBusy(nome);
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/capabilities/discovered/${encodeURIComponent(nome)}`, { method: 'DELETE' });
      const data = await res.json();
      addLog(data.message || 'Sugestão descartada.', 'text-neon-orange');
      setNotice({ text: data.message || 'Sugestão descartada.', kind: 'success' });
      await fetchDiscovered();
    } catch (error) {
      addLog(`Não consegui descartar a sugestão: ${error}`, 'text-red-400');
      setNotice({ text: 'Não consegui descartar a sugestão. Tente novamente.', kind: 'error' });
    } finally { setRoutineBusy(null); }
  };

  const fetchPolicy = async () => {
    setPolicyLoading(true); setPolicyError('');
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/pc/intervention/policy`);
      const data = await res.json();
      setPolicy(requirePolicy(data));
    } catch {
      setPolicyError('Não consegui consultar as permissões atuais. Os controles ficam indisponíveis até reconectar.');
    } finally { setPolicyLoading(false); }
  };

  const updatePolicy = async (newPolicy: InterventionPolicy) => {
    if (policyBusy || policyLoading || policyError) return;
    setPolicyBusy(true);
    try {
      const apiUrl = await invoke<string>("get_api_url");
      const res = await authenticatedFetch(`${apiUrl}/api/v1/pc/intervention/policy`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(newPolicy)
      });
      const data = await res.json();
      setPolicy(requirePolicy(data.policy));
      setNotice({ text: 'Permissões atualizadas.', kind: 'success' });
      addLog('Permissões de autonomia atualizadas.', 'text-neon-cyan');
    } catch (error) {
      addLog(`Não consegui salvar as permissões: ${error}`, 'text-red-400');
      setNotice({ text: 'Não consegui salvar. As permissões anteriores continuam em uso.', kind: 'error' });
    } finally { setPolicyBusy(false); }
  };

  useEffect(() => {
    fetchPolicy();
    fetchDiscovered();
  }, []);

  const appendMessage = (role: DesktopMessage['role'], text: string, id: string, agendaActions?: DesktopMessage['agendaActions'], taskActions?: DesktopMessage['taskActions'], messageActions?: DesktopMessage['messageActions']) => {
    setMessages(previous => previous.some(message => message.id === id) ? previous : [...previous.slice(-99), {
      id, role, text, agendaActions, taskActions, messageActions, time: new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })
    }]);
  };

  const addLog = (m: string, c: string = "text-gray-400") => {
    setLogs(prev => [...prev.slice(-99), { t: new Date().toLocaleTimeString(), m, c }]);
  };

  const updateWhatsAppDrafts = (drafts: WhatsAppDraft[]) => {
    whatsappDraftsRef.current = drafts;
    setWhatsAppDrafts(drafts);
  };

  const handleCommand = async (data: any, socket?: WebSocket | null) => {
    const id = String(data.id_comando || '');
    const previous = id ? commandResultsRef.current.get(id) : undefined;
    const finish = (status: 'concluido' | 'erro') => {
      if (id) {
        lastCommandRef.current = { id, comando: String(data.comando || data.acao || ''), status };
        commandResultsRef.current.set(id, status);
        if (commandResultsRef.current.size > 200) {
          const oldest = commandResultsRef.current.keys().next().value!;
          commandResultsRef.current.delete(oldest);
          desktopResultsRef.current.delete(oldest);
        }
        if (socket?.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ tipo_ws: 'COMANDO_RESULTADO', id_comando: id, status,
            resultado: audioResultsRef.current.get(id) ?? houseResultsRef.current.get(id) ?? desktopResultsRef.current.get(id) }));
        }
      }
    };
    if (previous) {
      if (previous !== 'executando') finish(previous);
      return;
    }
    if (id) commandResultsRef.current.set(id, 'executando');
    try {
      const cmd = data.comando || data.acao || 'CUSTOM';
      const param = pcCommandParam(cmd, data);

      // 🛡️ CHECK INTERVENTION POLICY (Super Poderes / Auto-Open)
      if (data.origem === "IA" && !(data.abertura_modo === "pedido" && data.abertura_autorizada === true) && !policyRef.current.auto_open_enabled && (cmd === "open_url" || cmd === "abrir_url" || cmd === "abrir_app" || cmd === "abrir_programa")) {
        addLog(`🛡️ Intervention blocked by policy (Auto-Open OFF): ${cmd} (${param})`, "text-neon-orange");
        finish('erro');
        return;
      }

      addLog(`⚡ Executing local PC command: ${cmd}`, "text-neon-cyan");

      if (cmd === 'preparar_whatsapp_pc') {
        if (whatsappDraftsRef.current.length >= 5) {
          throw new Error('Revise ou retire um dos cinco rascunhos do WhatsApp em Mensagens.');
        }
        const draft = readWhatsAppDraft(id, param);
        updateWhatsAppDrafts([draft, ...whatsappDraftsRef.current]);
        setPage('messages');
      } else if (cmd === 'audio_controle') {
        const audio = await audioQueueRef.current(param);
        audioResultsRef.current.set(id, { audio });
        if (audioResultsRef.current.size > 200) {
          audioResultsRef.current.delete(audioResultsRef.current.keys().next().value!);
        }
        const failed = ['erro', 'parcial', 'indeterminado', 'ocupado'].includes(audio.status);
        addLog(`Áudio: ${audio.codigo}`, failed ? 'text-red-400' : 'text-neon-cyan');
        finish(failed ? 'erro' : 'concluido');
        return;
      } else if (cmd === 'wake_ollie') {
        setPage('chat');
        await invoke('activate_window');
        if (listening.current!.enabled) await listening.current!.listenNow();
        requestAnimationFrame(() => chatInputRef.current?.focus());
        setMood('idle');
        if (!listening.current!.enabled) addLog('Ollie pronta. Digite seu comando.', 'text-neon-cyan');
      } else if (cmd === 'executar_cenario') {
        if (scenarioBusyRef.current) throw new Error('Já há um cenário em execução.');
        scenarioBusyRef.current = true;
        try {
          await invoke('execute_pc_command', { comando: cmd, parametro: param });
        } finally {
          scenarioBusyRef.current = false;
        }
      } else {
        const raw = await invoke<string>("execute_pc_command", { comando: cmd, parametro: param });
        if (fileCommands.has(cmd)) {
          const result = readFileResult(raw);
          if (id) desktopResultsRef.current.set(id, result);
        }
        if (cmd === 'system_status') {
          const result = readSystemResult(raw);
          if (id) desktopResultsRef.current.set(id, result);
        }
        if (windowQueries.has(cmd)) {
          const result = readWindowResult(raw, cmd);
          if (id) desktopResultsRef.current.set(id, result);
        }
        if (cmd === 'listar_controles') {
          const result = readInterfaceResult(raw);
          if (id) desktopResultsRef.current.set(id, result);
        }
        if (cmd === 'acionar_controle') {
          const result = readControlActionResult(raw);
          if (id) desktopResultsRef.current.set(id, result);
        }
        if (['abrir_app', 'abrir_programa', 'abrir_url', 'open_url', 'pesquisa_google', 'web_search', 'pesquisar'].includes(cmd)) {
          try {
            const result = JSON.parse(raw);
            if (typeof result.primeiro_plano === 'boolean') {
              if (id) desktopResultsRef.current.set(id, { primeiro_plano: result.primeiro_plano });
              if (!result.primeiro_plano) setNotice({ text: 'A abertura foi encaminhada, mas o Windows não confirmou a janela em primeiro plano.', kind: 'error' });
            }
          } catch { /* Older helpers return only a success status. */ }
        }
        if (cmd === 'casa_acao') {
          const result = JSON.parse(raw);
          if (typeof result.entity_id !== 'string' || !['on', 'off'].includes(result.state)) {
            throw new Error('O Home Assistant não confirmou o estado da luz.');
          }
          if (houseResultsRef.current.size >= 200) houseResultsRef.current.clear();
          houseResultsRef.current.set(id, { entity_id: result.entity_id, state: result.state });
        }
      }
      addLog(`✅ Executed successfully: ${cmd}`, "text-neon-cyan");
      finish('concluido');
    } catch (err) {
      addLog(`Erro ao executar: ${err}`, "text-red-400");
      setNotice({ text: `Não consegui concluir a ação: ${err}`, kind: 'error' });
      finish('erro');
    }
  };

  const sendChat = () => {
    const text = chatText.trim(), socket = socketRef.current;
    if (!text) return;
    const local = localReply(text);
    if (local) {
      setChatInput(''); setNotice(null);
      void local.then(async reply => { if (voiceEnabledRef.current) await listening.current!.speakExternal(reply); }).catch(() =>
        addLog('A resposta está no chat. A voz está indisponível.', 'text-neon-orange'));
      return;
    }
    if (socket?.readyState !== WebSocket.OPEN) {
      setNotice({ text: 'Esse pedido precisa do servidor. Seu rascunho continua aqui.', kind: 'error' });
      return;
    }
    const correlation = crypto.randomUUID();
    desktopReplies.current.expect(correlation);
    try {
      socket.send(JSON.stringify({ tipo_ws: 'CHAT_MESSAGE', texto: text, pacote: 'pc.chat', correlacao_id: correlation, canal: 'texto' }));
      appendMessage('user', text, `user-${correlation}`);
      addLog(`Você: ${text}`, 'text-white');
      setChatInput(''); setNotice(null); setMood('thinking');
    } catch {
      desktopReplies.current.forget(correlation);
      setNotice({ text: 'Não consegui enviar. Sua mensagem continua no campo para tentar novamente.', kind: 'error' });
    }
  };

  // --- Effects ---

  useEffect(() => {
    let mounted = true;
    let unlisten: (() => void) | undefined;
    void (async () => {
      const dispose = await listen<ListeningEvent>('desktop-listening', event => listening.current!.receive(event.payload));
      if (!mounted) { dispose(); return; }
      unlisten = dispose;
      const [preferences, devices] = await Promise.all([
        invoke<{enabled: boolean; device: number | null}>('desktop_listening_preferences'),
        invoke<{id: number; name: string; default: boolean}[]>('desktop_input_devices'),
      ]);
      if (!mounted) return;
      setInputDevices(devices);
      setInputDevice(preferences.device); inputDeviceRef.current = preferences.device;
      if (preferences.enabled) await listening.current!.start(preferences.device);
    })().catch(error => { if (mounted) addLog(`Voz local indisponível: ${error}`, 'text-neon-orange'); });
    return () => {
      mounted = false; unlisten?.();
      for (const request of pendingVoice.current.values()) request.reject(new Error('Conversa encerrada.'));
      void listening.current?.stop();
    };
  }, []);

  useEffect(() => {
    console.log("🚀 Ollie Master Next starting...");
    addLog("OLLIE Master Next // Neural Interface Initialized", "text-neon-cyan");

    let activeSocket: WebSocket | null = null;
    let isComponentMounted = true;
    let reconnectTimeout: number;
    let isConnecting = false;
    let unlistenHardware: Promise<any> | null = null;
    let unlistenWindow: Promise<any> | null = null;

    // Start Monitoring in Rust
    invoke("start_monitoring").catch(err => {
      addLog(`Failed to start Rust monitor: ${err}`, "text-red-400");
    });

    // Listen to Hardware Updates
    unlistenHardware = listen<HardwareUpdate>("hardware-update", (event) => {
      setHardwareReady(true);
      setCpu(event.payload.cpu);
      setRam(event.payload.ram);

      // Notify Cloud about hardware status including processes
      if (activeSocket && activeSocket.readyState === WebSocket.OPEN) {
        activeSocket.send(JSON.stringify({
          tipo_ws: "STATUS_PC",
          id: "PC_MASTER",
          stats: {
            cpu: event.payload.cpu,
            ram: event.payload.ram,
            online: true,
            processes: event.payload.processes,
            audio_state: event.payload.audio_state,
            mic_mute: event.payload.mic_mute,
            ultimo_comando: lastCommandRef.current
          }
        }));
      }
    });

    // Listen to Window Updates
    let lastLogProcess = "";
    unlistenWindow = listen<WindowUpdate>("window-update", (event) => {
      setVision({ process: event.payload.process, title: event.payload.title });

      // Deduplicação de logs
      if (event.payload.process !== lastLogProcess) {
        addLog(`Activity Detected: ${event.payload.process}`, "text-neon-cyan");
        lastLogProcess = event.payload.process;
      }

      // Notify Cloud about activity
      if (activeSocket && activeSocket.readyState === WebSocket.OPEN) {
        activeSocket.send(JSON.stringify({
          tipo_ws: "PC_ACTIVITY",
          payload: { processo: event.payload.process, titulo: event.payload.title }
        }));
      }
    });

    const localAi = createLocalAiBridge(r => invoke<LocalAiResult>('generate_local_ai', {
      prompt: r.prompt, system: r.system, maxTokens: r.max_tokens,
    }));
    let aiProbeTimer: number | undefined;
    const setupWS = async () => {
      if (!isComponentMounted || isConnecting) return;
      isConnecting = true;

      try {
        const cloudUrl = await invoke<string>("get_cloud_url");
        addLog(`Connecting to: ${cloudUrl}`, "text-gray-500 text-[10px]");

        const token = await invoke<string>("get_auth_token");
        if (!isComponentMounted) return;
        const ws = new WebSocket(cloudUrl, ["ollie", `bearer.${token}`]);
        activeSocket = ws;
        socketRef.current = ws;

        ws.onopen = () => {
          isConnecting = false;
          if (!isComponentMounted) { ws.close(); return; }
          setIsConnected(true);
          addLog("📡 Sincronização com Cloud concluída.", "text-neon-cyan");
          ws.send(JSON.stringify({ tipo_ws: "REGISTRO", id: "PC_MASTER", capacidades: ["CASA"] }));
          const announceAi = async () => {
            const state = await invoke<{ disponivel: boolean }>('probe_local_ai').catch(() => ({ disponivel: false }));
            if (isComponentMounted && activeSocket === ws && ws.readyState === WebSocket.OPEN) {
              ws.send(JSON.stringify({ tipo_ws: 'REGISTRO', id: 'PC_MASTER', capacidades: state.disponivel ? ['CASA', 'LOCAL_LLM'] : ['CASA'] }));
            }
          };
          void announceAi();
          window.clearInterval(aiProbeTimer);
          aiProbeTimer = window.setInterval(() => void announceAi(), 60000);
        };

        ws.onmessage = (event) => {
          if (!isComponentMounted) return;
          let data;
          try { data = JSON.parse(event.data); } catch { return; }
          if (data.tipo_ws === 'IA_SOLICITACAO') {
            void localAi(data, result => {
              if (isComponentMounted && activeSocket === ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(result));
            });
            return;
          }

          if (data.tipo_ws === "CHAT_RESPONSE") {
            addLog(`🤖 OLLIE: ${data.texto}`, "text-neon-purple text-[13px] font-bold");
            setMood("idle");
            const reply = desktopReplies.current.consume(data);
            if (reply) appendMessage('ollie', reply, String(data.id || `${data.correlacao_id}:${reply}`),
              Array.isArray(data.acoes_agenda) ? data.acoes_agenda.filter((a: any) => a && typeof a.id === 'string' && typeof a.quando === 'string' && typeof a.texto === 'string') : [], decodeTaskActions(data.acoes_tarefas), decodeMessageActions(data.acoes_mensagens));
            const voiceRequest = pendingVoice.current.get(data.correlacao_id);
            if (reply && voiceRequest) {
              voiceRequest.resolve(reply);
              return;
            }
            if (reply && voiceEnabledRef.current) {
              void listening.current!.speakExternal(reply).catch(() =>
                addLog('Não consegui reproduzir a voz. A resposta continua no chat.', 'text-neon-orange'));
            }
          }

          if (data.tipo_ws === 'NOTIFICACAO' && data.acao_tipo === 'AGENDA_REVISAR' && typeof data.texto === 'string') {
            appendMessage('ollie', data.texto, String(data.id || `agenda-${data.acao_parametro}`),
              [{ id: String(data.acao_parametro), texto: 'Ver na agenda', quando: '', tipo: 'compromisso' }]);
            setNotice({ text: data.texto, kind: 'success' });
          }

          if (data.tipo_ws === 'NOTIFICACAO' && data.acao_tipo === 'TAREFA_REVISAR' && typeof data.texto === 'string') {
            appendMessage('ollie', data.texto, String(data.id || `tarefa-${data.acao_parametro}`), [],
              decodeTaskActions([{ id: data.acao_parametro, texto: 'Revisar tarefa', quando: '' }]));
            setNotice({ text: data.texto, kind: 'success' });
          }

          if (data.tipo_ws === 'NOTIFICACAO' && data.acao_tipo === 'MENSAGENS_REVISAR' && typeof data.texto === 'string') {
            appendMessage('ollie', data.texto, String(data.id || 'mensagens-revisar'), [], [],
              decodeMessageActions([{ id: data.acao_parametro || 'pendentes', texto: 'Revisar mensagens' }]));
            setNotice({ text: data.texto, kind: 'success' });
          }

          if (data.comando && data.tipo_ws === 'COMANDO_PC') {
            addLog(`⚡ EXEC_CMD: ${data.comando.toUpperCase()}`, "text-neon-cyan");
            void handleCommand(data, ws);
          }

          if (data.mood) setMood(data.mood);

          if (data.tipo_ws === "REGISTRO_OK") {
            addLog("✅ Autenticação confirmada pelo cérebro.", "text-neon-cyan");
            setIsConnected(true);
            void fetchVoiceConfig();
          }

          if (data.tipo_ws === "STATUS_PC" && data.id === "PC_MASTER") {
             setIsConnected(true);
          }
        };

        ws.onclose = event => {
          window.clearInterval(aiProbeTimer);
          for (const request of pendingVoice.current.values()) request.reject(new Error('A conexão com a Ollie foi interrompida.'));
          isConnecting = false;
          if (!isComponentMounted || activeSocket !== ws) return;
          setIsConnected(false); setMood('idle');
          if (event.code === 1001 && event.reason === "New master session started") {
            addLog("Outra janela da Ollie assumiu a conexão do PC.", "text-neon-orange");
            return;
          }
          addLog("❌ Falha de link: Cloud connection lost.", "text-red-400");
          clearTimeout(reconnectTimeout);
          reconnectTimeout = window.setTimeout(setupWS, 10000); // Aumentado para 10s para evitar spam
        };

        ws.onerror = (err) => {
          isConnecting = false;
          if (!isComponentMounted) return;
          console.error("WS Error:", err);
          addLog(`WS Error: Connection issues detected.`, "text-red-500");
        };

      } catch (err) {
        isConnecting = false;
        if (isComponentMounted) addLog(`Setup Error: ${err}`, "text-red-400");
      }
    };

    reconnectRef.current = () => {
      for (const request of pendingVoice.current.values()) request.reject(new Error('Conexão reiniciada.'));
      if (reconnectTimeout) window.clearTimeout(reconnectTimeout);
      void desktopVoice.current?.stop().catch(() => {});
      if (activeSocket) {
        activeSocket.onclose = null;
        activeSocket.close();
      }
      isConnecting = false;
      void setupWS();
    };
    void setupWS();

    return () => {
      isComponentMounted = false;
      window.clearInterval(aiProbeTimer);
      if (unlistenHardware) unlistenHardware.then(u => u());
      if (unlistenWindow) unlistenWindow.then(u => u());
      if (activeSocket) activeSocket.close();
      if (reconnectTimeout) window.clearTimeout(reconnectTimeout);
    };
  }, []);

  if (island) {
    const reply = [...messages].reverse().find(message => message.role === 'ollie');
    const phase = listeningPhase === 'listening' ? 'listening'
      : mood === 'thinking' ? 'thinking' : listeningPhase === 'speaking' ? 'speaking' : 'ready';
    const visibleNotice = focusMode && notice?.kind === 'success' ? null : notice;
    const response = visibleNotice?.text || (phase === 'listening' ? heardText : reply?.text);
    return <main className="ollie-island" data-phase={phase} style={{ '--voice-level': 1 + Math.min(1, microphoneLevel * 8) } as React.CSSProperties} onKeyDown={event => {
      if (event.key === 'Escape') void invoke('hide_desktop_island');
    }}>
      <div className="ollie-shell">
        <header>
          <LivingCore state={coreState(listeningPhase, mood === 'thinking', notice?.kind === 'error', visibleNotice?.kind === 'success', focusMode && phase === 'ready' && notice?.kind !== 'error')} level={microphoneLevel} speaking={phase === 'speaking'} />
          <strong>Ollie</strong>
          <span className="ollie-state" aria-live="polite">{{ready:'', listening:'Ouvindo', thinking:'Pensando', speaking:'Falando'}[phase]}</span>
          <button type="button" aria-pressed={focusMode} onClick={toggleFocus}>Foco</button>
          <button title="Abrir central" aria-label="Abrir central" onClick={() => void invoke('desktop_island', { compact: false })}>↗</button>
          <button title="Ocultar" aria-label="Ocultar Ollie" onClick={() => void invoke('hide_desktop_island')}>×</button>
        </header>
        <form onSubmit={event => { event.preventDefault(); sendChat(); }}>
          <input autoFocus value={chatText} onChange={event => setChatInput(event.target.value)} placeholder="O que vamos fazer?" aria-label="Mensagem para Ollie" />
          <button type="button" onClick={() => void (phase === 'listening' ? listening.current!.cancel() : listening.current!.listenNow())}>{phase === 'listening' ? 'Parar' : 'Voz'}</button>
          <button className="ollie-send" type="submit" aria-label="Enviar" disabled={!chatText.trim() || mood === 'thinking'}>↑</button>
        </form>
        <div className="ollie-response" data-open={Boolean(response)}>
          <div className="ollie-island-reply" aria-live="polite">{response}</div>
        </div>
      </div>
    </main>;
  }

  return <DesktopInterface
    whatsappDrafts={whatsappDrafts}
    onRemoveWhatsAppDraft={id => updateWhatsAppDrafts(whatsappDraftsRef.current.filter(item => item.id !== id))}
    page={page} onPage={setPage} connected={isConnected} thinking={mood === 'thinking'}
    cpu={hardwareReady ? cpu : null} ram={hardwareReady ? ram : null} vision={vision} messages={messages} logs={logs}
    draft={chatText} onDraft={setChatInput} onSend={sendChat} inputRef={chatInputRef}
    voiceEnabled={voiceEnabled} onToggleVoice={() => {
      const enabled = !voiceEnabled;
      setVoiceEnabled(enabled); localStorage.setItem('ollie.desktopVoice', String(enabled));
      if (!enabled) void desktopVoice.current!.stop().catch(() => {});
    }} onTestVoice={() => {
      if (!voiceEnabledRef.current) { setVoiceEnabled(true); localStorage.setItem('ollie.desktopVoice', 'true'); }
      void listening.current!.speakExternal('Oi! Sou a Ollie. Essa é minha voz mais natural no computador.')
        .catch(() => setNotice({ text: 'Não consegui reproduzir o teste de voz.', kind: 'error' }));
    }}
    selectedVoice={selectedVoice} voicesList={voicesList} onUpdateVoice={voice => void updateVoiceConfig(voice)}
    listeningEnabled={listening.current.enabled} phase={listeningPhase} level={microphoneLevel} heard={heardText}
    devices={inputDevices} device={inputDevice} onListening={enabled => void changeListening(enabled)}
    onDevice={device => { setInputDevice(device); inputDeviceRef.current = device; void changeListening(listening.current!.enabled, device); }}
    onListenNow={() => {
      setPage('chat');
      void (async () => {
        if (!listening.current!.enabled) await changeListening(true);
        await listening.current!.listenNow();
      })();
    }} onCancel={() => void listening.current!.cancel()}
    onReconnect={() => reconnectRef.current()} onScan={() => void handleCommand({ comando: 'estudar_pc' })}
    onHardware={() => void handleCommand({ comando: 'inicializar_hardware' })}
    policy={policy} policyLoading={policyLoading} policyError={policyError} policyBusy={policyBusy}
    onPolicy={value => void updatePolicy(value)} onRefreshPolicy={() => void fetchPolicy()}
    routines={discoveredRoutines} routinesLoading={routinesLoading} routinesError={routinesError} routineBusy={routineBusy}
    onRefreshRoutines={() => void fetchDiscovered()} onApprove={name => void approveRoutine(name)} onReject={name => void rejectRoutine(name)}
    focusMode={focusMode} onToggleFocus={toggleFocus}
    notice={focusMode && notice?.kind === 'success' ? null : notice} onDismissNotice={() => setNotice(null)}
  />;
}
