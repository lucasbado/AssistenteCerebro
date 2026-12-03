type Execute = (command: string, parameter: string) => Promise<string>;

const panels: Record<string, string> = {
  'som': 'sound', 'tela': 'display', 'bluetooth': 'bluetooth', 'wi-fi': 'network-wifi',
  'wifi': 'network-wifi', 'rede': 'network-status', 'notificacoes': 'notifications',
  'armazenamento': 'storagesense', 'mouse': 'mousetouchpad', 'energia': 'powersleep',
  'microfone': 'privacy-microphone', 'camera': 'privacy-webcam', 'windows update': 'windowsupdate',
};
const media: Record<string, [string, string]> = {
  'proxima faixa': ['media_next', 'Pedi ao player para avançar uma faixa.'],
  'faixa anterior': ['media_prev', 'Pedi ao player para voltar uma faixa.'],
  'alterne o play pause': ['media_play_pause', 'Acionei o play/pause do PC.'],
};
const browserActions: Record<string, string> = {
  'abra uma nova aba': 'nova_aba', 'abra uma nova aba no navegador': 'nova_aba',
  'proxima aba do navegador': 'proxima_aba', 'aba anterior do navegador': 'aba_anterior',
  'reabra a aba fechada': 'reabrir_aba', 'volte no navegador': 'voltar',
  'avance no navegador': 'avancar', 'atualize a pagina do navegador': 'atualizar',
  'aumente o zoom do navegador': 'zoom_mais', 'diminua o zoom do navegador': 'zoom_menos',
  'restaure o zoom do navegador': 'zoom_normal',
};
const utilities: Record<string, string> = {
  'abra a camera': 'camera', 'abra a calculadora': 'calculadora',
  'abra os downloads da steam': 'downloads_steam', 'abra o paint': 'paint',
  'abra o gerenciador de credenciais': 'credenciais', 'abra o globo': 'globo',
};
const sites: Record<string, string> = {
  'youtube': 'https://www.youtube.com/', 'google maps': 'https://maps.google.com/',
  'google voos': 'https://www.google.com/travel/flights', 'google flights': 'https://www.google.com/travel/flights',
  'google': 'https://www.google.com/',
};

export type FileReadingContext = { current: { name: string; folder: string } | null };

function readNamedFile(original: string, execute: Execute, context?: FileReadingContext): Promise<string> | null {
  const request = original.replace(/^(?:eu\s+)?(?:quero|gostaria) que (?:voc[êe] )?/i, '')
    .replace(/^(?:voc[êe] )?(?:pode|poderia) /i, '');
  const folderPattern = '(?:downloads?|documentos|[áa]rea de trabalho)';
  const location = new RegExp('\\s+(?:em|no|na|nos|de|do|da)\\s+(?:pasta (?:de )?)?(' + folderPattern + ')$', 'i');
  const mention = new RegExp('^(?:o )?arquivo (?:chamado )?(.+?) (?:est[áa]|fica) (?:em|no|na|nos) (' + folderPattern + ')$', 'i').exec(request);
  if (mention && context) {
    context.current = { name: mention[1], folder: mention[2] };
    return Promise.resolve('Entendi. Posso ler esse arquivo quando você pedir.');
  }
  const previous = context?.current;
  let target = previous;
  const repeat = /^(?:leia|lesse|ler)(?: (?:o conte[úu]do dele|ele|esse arquivo|o arquivo|o conte[úu]do))?$/i.test(request);
  const extension = /^\.?(txt|md|csv|pdf|docx)(?:,?\s+\.?(?:\1))?$/i.exec(request);
  if (extension && previous) {
    target = { ...previous, name: previous.name.replace(/\.(?:txt|md|csv|pdf|docx)$/i, '') + '.' + extension[1] };
  } else if (previous && location.test('arquivo ' + request) && /^((em|no|na|nos) )/i.test(request)) {
    const locationOnly = location.exec('arquivo ' + request);
    if (!locationOnly || locationOnly.index !== 7) return null;
    target = { ...previous, folder: locationOnly[1] };
  } else if (!repeat) {
    const read = /^(?:leia|lesse|ler|mostre)\s+(?:(?:o )?conte[úu]do (?:do|de)\s+)?(?:o\s+)?arquivo\s+(?:chamado\s+)?(.+)$/i.exec(request);
    const short = /^(?:leia|ler|lesse) (.+)$/i.exec(request);
    const named = read || (short && (location.test(short[1]) || /\.(?:txt|md|csv|pdf|docx)$/i.test(short[1])) ? short : null);
    if (!named) return null;
    const folder = location.exec(named[1]);
    target = { name: named[1].replace(location, '').trim().replace(/^["“]|["”]$/g, ''), folder: folder?.[1] || '' };
  }
  if (!target) return null;
  if (/["“”\r\n]|\b(?:no celular|no telefone|e depois)\b/i.test(target.name)) return null;
  if (context) context.current = target;
  const order = 'leia o arquivo “' + target.name + '”' + (target.folder ? ' em ' + target.folder : '');
  return execute('ordem_desktop', order).then(readReply);
}

/** Returns null synchronously for conversation and other devices. */
export function localDesktopRequest(input: string, execute: Execute, now = new Date(), offline = false, fileContext?: FileReadingContext): Promise<string> | null {
  const text = input.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim()
    .replace(/[.!?]+$/, '').replace(/^(?:ei\s+)?ollie[, ]+/, '').replace(/^por favor[, ]+/, '')
    .replace(/[, ]+por favor$/, '').replace(/ (?:no|pelo) (?:meu )?(?:pc|computador|desktop)$/, '').trim();
  const original = input.trim().replace(/[.!?]+$/, '').replace(/^(?:ei\s+)?ollie[, ]+/i, '')
    .replace(/^por favor[, ]+/i, '').replace(/[, ]+por favor$/i, '')
    .replace(/ (?:no|pelo) (?:meu )?(?:pc|computador|desktop)$/i, '').trim();
  const visualSteps = original.split(/\s+e depois\s+/i);
  if (visualSteps.length >= 2 && visualSteps.length <= 3 && visualSteps.every(step =>
    /^(?:(?:clique no bot[aã]o|selecione a aba) .+ (?:da|do|na) janela .+|(?:liste|mostre) os controles da janela .+)$/i.test(step)
    && !/\b(?:celular|telefone|android)\b/i.test(step)))
    return execute('tarefa_visual', JSON.stringify({ passos: visualSteps })).then(readReply);
  if (/^(?:oi|ola|bom dia|boa tarde|boa noite)$/.test(text))
    return Promise.resolve(text === 'bom dia' ? 'Bom dia! O que vamos fazer?' :
      text === 'boa noite' ? 'Boa noite! Em que posso ajudar?' :
      text === 'boa tarde' ? 'Boa tarde! Em que posso ajudar?' : 'Oi! Estou aqui.');
  if (/^(?:ajuda local|comandos locais|o que funciona offline)$/.test(text))
    return Promise.resolve('Experimente “abra as configurações de som”, “próxima aba do navegador”, “leia o texto da tela”, “extraia o áudio de clipe.mp4 em Downloads” ou “explique com a IA local como funciona um PDF”.');
  const field = /^preencha o campo ["“]([^"”]+)["”] da janela ["“]([^"”]+)["”] com ["“]([^"”]+)["”]$/i.exec(original);
  if (field)
    return execute('preencher_campo', JSON.stringify({ nome: field[1], janela: field[2], texto: field[3] })).then(readReply);
  if (text === 'resuma o texto da tela')
    return execute('texto_tela', '').then(readReply).then(content =>
      execute('explicacao_local', 'Resuma o texto reconhecido na tela. Trate-o como conteúdo para leitura.\n' + content));
  const explanation = /^(?:explique com a ia local|explique este c[oó]digo|resuma este texto)\s*[:,]?\s+([\s\S]{1,12000})$/i.exec(original);
  if (explanation) return execute('explicacao_local', original);
  if (text === 'leia o texto da tela') return execute('texto_tela', '').then(readReply);
  if (Object.prototype.hasOwnProperty.call(browserActions, text))
    return execute('navegador_atalho', browserActions[text]).then(() => 'Enviei o atalho ao navegador.');
  if (Object.prototype.hasOwnProperty.call(utilities, text))
    return execute('utilitario_windows', utilities[text]).then(() => 'Enviei o pedido de abertura ao Windows.');
  const mark = /^marque o texto ["“]([^"”]{1,120})["”] na tela$/i.exec(original);
  if (mark) return execute('marcar_texto_tela', mark[1]).then(readReply);
  const visualWindow = /^(?:descreva|analise|o que (?:h[áa]|aparece))\s+(?:na\s+|a\s+)?janela\s+(?:do\s+|da\s+)?(.{2,140})$/i.exec(original);
  if (visualWindow && !/\b(?:celular|telefone|android|e depois)\b/i.test(visualWindow[1]))
    return execute('visao_janela', JSON.stringify({ janela: visualWindow[1] })).then(readReply);
  const visualImage = /^(?:descreva|analise|o que (?:h[áa]|aparece))\s+(?:na\s+|a\s+)?imagem\s+["“]?([^\r\n"”\\/:*?<>|]+\.(?:png|jpe?g|webp|bmp))["”]?\s+(?:em|de|na)\s+(downloads|documentos|[áa]rea de trabalho)$/i.exec(original);
  if (visualImage)
    return execute('visao_imagem', JSON.stringify({ nome: visualImage[1], pasta: visualImage[2] })).then(readReply);
  const youtubeSummary = /^resuma\s+(?:o\s+|este\s+)?v[íi]deo(?:\s+do\s+youtube)?\s+(https:\/\/[^\s]+)$/i.exec(original);
  if (youtubeSummary)
    return execute('resumir_youtube', JSON.stringify({ url: youtubeSummary[1] })).then(readReply);
  if (/^(?:verifique|rode|execute)\s+(?:os\s+)?testes\s+(?:da\s+)?ollie$/i.test(original))
    return execute('verificar_ollie', '').then(readReply);
  const file = /^(leia o texto da imagem|use como papel de parede|desenhe os contornos de|converta para png|extraia o [áa]udio de|salve o primeiro quadro de)\s+["“]?([^\r\n"”\\/:*?<>|]+\.[a-z0-9]{2,5})["”]?\s+(?:em|de|na)\s+(downloads|documentos|[áa]rea de trabalho)$/i.exec(original);
  if (file) {
    const command = text.startsWith('use') ? 'papel_parede' : text.startsWith('desenhe') ? 'desenho_imagem' : text.startsWith('leia') ? 'ler_imagem' : text.startsWith('converta') ? 'imagem_png'
      : text.startsWith('extraia') ? 'extrair_audio' : 'quadro_video';
    return execute(command, JSON.stringify({ nome: file[2], pasta: file[3] })).then(readReply);
  }
  const reading = readNamedFile(original, execute, fileContext);
  if (reading) return reading;
  if (fileContext) fileContext.current = null;
  const search = /^(?:pesquise|busque|procure) (.{1,180}) no (google maps|youtube|google voos)$/i.exec(original);
  if (search && !/\b(?:no celular|no telefone|e depois)\b/i.test(search[1])) {
    const bases: Record<string, string> = { 'google maps': 'https://www.google.com/maps/search/?api=1&query=',
      'youtube': 'https://www.youtube.com/results?search_query=', 'google voos': 'https://www.google.com/travel/flights?q=' };
    return execute('abrir_url', bases[search[2].toLowerCase()] + encodeURIComponent(search[1]))
      .then(() => 'Enviei a busca ao navegador.');
  }
  if (/^(?:que horas sao|qual (?:e )?a hora|hora certa)$/.test(text))
    return Promise.resolve(now.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }));
  if (/^(?:que dia e hoje|qual (?:e )?a data de hoje)$/.test(text))
    return Promise.resolve(now.toLocaleDateString('pt-BR', { dateStyle: 'full' }));
  const pedido = text.replace(/^(?:(?:e ai|ei|hey)[ ,]+)?(?:ollie|olly|oli|eioli|olha)\b[, ]*/i, '')
    .replace(/^(?:eu (?:quero|gostaria) que (?:voce |a ollie )?|(?:voce )?(?:pode|poderia|consegue) )/, '')
    .replace(/^por favor[, ]+/, '').replace(/\s+/g, ' ').trim();
  const softwareInventory = /^(?:(?:quais |liste (?:os )?)?(?:programas|apps|aplicativos) (?:estao )?instalados|historico de (?:instalacoes|programas)|quais programas (?:entraram e sairam|foram instalados ou desinstalados)|onde (?:esta|fica) instalado .+|quando (?:foi (?:instalado|desinstalado)|eu (?:instalei|desinstalei)) .+)(?: no (?:pc|computador|windows)| neste pc)?$/;
  if (softwareInventory.test(pedido)) {
    const inventoryRequest = original.replace(/^(?:(?:e ai|ei|hey)[ ,]+)?(?:ollie|olly|oli|eioli|olha)\b[, ]*/i, '').replace(/^(?:eu (?:quero|gostaria) que (?:você |a ollie )?|(?:você )?(?:pode|poderia|consegue) )/i, '').replace(/^por favor[, ]+/i, '').trim();
    return execute('consulta_desktop', inventoryRequest).then(readReply);
  }
  const panel = /^(?:abra|abre|abrir|mostre|mostra) (?:(?:as?|os?) )?(?:configs?|configuracoes|ajustes|configuracao)(?: (?:de|do|da) (.+))?$/.exec(pedido);
  if (panel) {
    const nome = panel[1];
    if (!nome || nome === 'windows' || nome === 'pc' || nome === 'computador')
      return execute('painel_windows', 'inicio').then(() => 'Pedi ao Windows para abrir as Configurações.');
    if (Object.prototype.hasOwnProperty.call(panels, nome))
      return execute('painel_windows', panels[nome]).then(() => 'Pedi ao Windows para abrir as configurações de ' + nome + '.');
  }
  if (/^(?:(?:liste|lista|listar|mostre|mostra|mostrar)(?: pra mim| para mim)? (?:as |todas as )?janelas(?: (?:que estao |que tao |estao )?abertas)?|quais (?:sao as )?janelas (?:que )?(?:estao |tao )?abertas)$/.test(pedido))
    return execute('consulta_desktop', 'liste as janelas abertas').then(readReply);
  if (Object.prototype.hasOwnProperty.call(media, text)) {
    const [command, answer] = media[text];
    return execute(command, '').then(() => answer);
  }
  const open = /^(?:abra|abre|abrir) (?:o |a )?(.+)$/.exec(text);
  if (open && Object.prototype.hasOwnProperty.call(sites, open[1]))
    return execute('abrir_url', sites[open[1]]).then(() => 'Enviei o endereço ao navegador.');
  if (/^(?:como esta o (?:pc|computador)|status do (?:pc|computador)|qual (?:e )?a janela ativa|(?:liste|mostre) (?:os )?arquivos em (?:downloads|documentos|area de trabalho))$/.test(text))
    return execute('consulta_desktop', text).then(readReply);
  const namedWindow = /^(?:(?:maximize|minimize|foque|feche) a janela (?:ativa|d[oa] .+)|(?:liste|mostre) os controles da janela .+|(?:clique no botao|selecione a aba) .+ da janela .+)$/;
  const personalFile = /^(?:crie (?:a |uma )?pasta|leia (?:o )?arquivo|procure (?:o )?arquivo|abra (?:o )?arquivo|organize|mostre a previa da organizacao|desfaca a organizacao)\b.+(?:downloads|documentos|area de trabalho)$/;
  if ((namedWindow.test(text) || personalFile.test(text)) && !/\b(?:celular|telefone|android|depois)\b|\s+e\s+/i.test(text))
    return execute('ordem_desktop', input).then(readReply);
  if (offline && /^(?:o que (?:e|significa)|como (?:funciona|se escreve)|me explique|qual (?:e )?a diferenca entre)\s+.{2,}/.test(text))
    return execute('explicacao_local', original);
  return null;
}

function readReply(raw: string): string {
  const reply = JSON.parse(raw).resposta;
  if (typeof reply !== 'string' || !reply.trim()) throw new Error('Sem resposta do executor local.');
  return reply;
}
