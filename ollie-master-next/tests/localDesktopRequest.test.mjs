import assert from 'node:assert/strict';
import { test } from 'node:test';
import { localDesktopRequest } from '../src/localDesktopRequest.ts';

test('hora local dispensa executor e destino remoto continua no roteador', async () => {
  const fail = () => { throw new Error('ação inesperada'); };
  assert.equal(await localDesktopRequest('Ei Ollie, que horas são?', fail, new Date(2026, 1, 1, 13, 45)), '13:45');
  for (const text of ['Abra a câmera no celular', 'Não abra uma nova aba', 'Abra a câmera e abra o Google',
    'Mostre os ajustes de som no telefone', 'Abra o YouTube no PC e no celular'])
    assert.equal(localDesktopRequest(text, fail), null);
});

test('ações locais preservam o nome do arquivo e codificam termos de busca', async () => {
  const calls = [];
  const run = async (...args) => { calls.push(args); return JSON.stringify({resposta: 'OK'}); };
  assert.equal(await localDesktopRequest('Leia o texto da imagem “Férias.JPG” em Downloads', run), 'OK');
  assert.deepEqual(JSON.parse(calls[0][1]), { nome: 'Férias.JPG', pasta: 'Downloads' });
  await localDesktopRequest('Pesquise São Paulo & Santos no Google Maps', run);
  assert.equal(new URL(calls[1][1]).searchParams.get('query'), 'São Paulo & Santos');
  await localDesktopRequest('Abra as configurações de som no PC', run);
  assert.deepEqual(calls[2], ['painel_windows', 'sound']);
});

test('pedido da interface e leitura em voz alta preservam dados locais', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, param]); return JSON.stringify({resposta:'teste'}); };
  await localDesktopRequest('Preencha o campo “Nome” da janela “Teste” com “Olívia”', run);
  assert.deepEqual(JSON.parse(calls[0][1]), {nome:'Nome', janela:'Teste', texto:'Olívia'});
  await localDesktopRequest('Resuma o texto da tela', run);
  assert.equal(calls[1][0], 'texto_tela');
  assert.equal(calls[2][0], 'explicacao_local');
  await localDesktopRequest('Marque o texto “Configurações” na tela', run);
  assert.deepEqual(calls[3], ['marcar_texto_tela','Configurações']);
});

test('frases faladas chegam aos executores locais, com o destino preservado', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, param]); return JSON.stringify({resposta:'resultado real'}); };
  for (const frase of ['Eu quero que você liste as janelas que estão abertas.', 'Quais janelas estão abertas?', 'listar as janelas']) {
    assert.equal(await localDesktopRequest(frase, run), 'resultado real');
    assert.deepEqual(calls.at(-1), ['consulta_desktop', 'liste as janelas abertas']);
  }
  for (const frase of ['E aí olha, abre as configurações', 'Abra as configurações do Windows', 'abrir as configs']) {
    await localDesktopRequest(frase, run);
    assert.deepEqual(calls.at(-1), ['painel_windows', 'inicio']);
  }
  for (const frase of ['Não abra as configurações.', 'Ah, para as configurações.', 'Abra as configurações no celular',
    'Lische e a Zaba Zabetos', 'Não quero que você liste as janelas']) {
    assert.equal(localDesktopRequest(frase, run), null);
  }
});

test('leitura usa o arquivo real por nome e mantém a referência em pedidos seguidos', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, param]); return JSON.stringify({resposta:'conteúdo lido'}); };
  const context = { current: null };
  const ask = text => localDesktopRequest(text, run, new Date(), false, context);
  assert.equal(await ask('Leia o conteúdo do arquivo carta em downloads.'), 'conteúdo lido');
  assert.deepEqual(calls.pop(), ['ordem_desktop','leia o arquivo “carta” em downloads']);
  await ask('O arquivo chamado Carta está no Downloads.');
  await ask('Eu gostaria que você lesse o conteúdo dele');
  assert.deepEqual(calls.pop(), ['ordem_desktop','leia o arquivo “Carta” em Downloads']);
  await ask('.txt, .txt');
  await ask('Eu quero que você leia');
  assert.deepEqual(calls.pop(), ['ordem_desktop','leia o arquivo “Carta.txt” em Downloads']);
  await ask('Leia o arquivo Carta');
  assert.deepEqual(calls.pop(), ['ordem_desktop','leia o arquivo “Carta”']);
});

test('leitura de PDF e Word vai ao leitor de arquivos', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, param]); return JSON.stringify({resposta:'texto do documento'}); };
  await localDesktopRequest('Leia o arquivo relatorio.pdf em Documentos', run);
  await localDesktopRequest('Leia contrato.docx em Downloads', run);
  assert.deepEqual(calls, [
    ['ordem_desktop', 'leia o arquivo “relatorio.pdf” em Documentos'],
    ['ordem_desktop', 'leia o arquivo “contrato.docx” em Downloads'],
  ]);
});

test('tarefa visual envia passos explícitos na ordem ao executor', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, param]); return JSON.stringify({resposta:'Passo 1 confirmado. Passo 2 confirmado.'}); };
  const pedido = 'Clique no botão Conversa da janela Ollie e depois selecione a aba Início da janela Navegador';
  assert.match(await localDesktopRequest(pedido, run), /Passo 2 confirmado/);
  assert.deepEqual(calls[0], ['tarefa_visual', JSON.stringify({passos:[
    'Clique no botão Conversa da janela Ollie', 'selecione a aba Início da janela Navegador',
  ]})]);
  assert.equal(localDesktopRequest('Clique no botão Conversa da janela Ollie e depois desligue o PC', run), null);
});

test('visão sob pedido distingue janela e imagem local', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, JSON.parse(param)]); return JSON.stringify({resposta:'Analisei a imagem com Gemini.'}); };
  await localDesktopRequest('Descreva a janela do WhatsApp', run);
  await localDesktopRequest('Descreva a imagem painel.png em Downloads', run);
  assert.deepEqual(calls, [
    ['visao_janela', {janela:'WhatsApp'}],
    ['visao_imagem', {nome:'painel.png', pasta:'Downloads'}],
  ]);
  assert.equal(localDesktopRequest('Descreva a janela do WhatsApp no celular', run), null);
});

test('resumo de vídeo envia o link sem tratá-lo como busca genérica', async () => {
  const calls = [];
  const run = async (cmd, param) => { calls.push([cmd, JSON.parse(param)]); return JSON.stringify({resposta:'Resumo do vídeo: teste'}); };
  assert.match(await localDesktopRequest('Resuma o vídeo https://youtu.be/9hE5-98ZeCg', run), /Resumo do vídeo/);
  assert.deepEqual(calls, [['resumir_youtube', {url:'https://youtu.be/9hE5-98ZeCg'}]]);
});

test('verificação da Ollie aciona somente a rotina fixa de testes', async () => {
  const calls = [];
  const run = async (...args) => { calls.push(args); return JSON.stringify({resposta:'Verificação da Ollie'}); };
  assert.equal(await localDesktopRequest('Verifique os testes da Ollie', run), 'Verificação da Ollie');
  assert.deepEqual(calls, [['verificar_ollie', '']]);
});
