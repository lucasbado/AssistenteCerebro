# Ollie no Windows e JARVIS CyberBot

Comparação do código de `G:\Nova pasta (2)` com o AssistenteCell em 1º de dezembro de 2026. Os 41 módulos da pasta `actions` estão agrupados abaixo. “Existente” descreve uma implementação encontrada no código. Os testes realizados estão no fim do documento.

| Módulos do JARVIS | Cobertura na Ollie | Recorte funcional |
|---|---|---|
| `open_app`, `fechar_app`, `janelas_windows` | Existente e ampliada | Abre apps cadastrados, observa, foca, maximiza, minimiza e fecha janelas. Pedidos diretos de janela podem ser feitos localmente. |
| `system_monitor`, `relogio_falado` | Existente e ampliada | CPU, memória e ocupação do disco pelo executor local. Hora e data pelo relógio do PC. |
| `browser_control`, `computer_settings` | Parcial | Abas, histórico de navegação, recarregar, zoom, áudio, janelas e abertura de painéis específicos do Windows. Abrir os ajustes de energia ou de tela permite ao usuário alterar a configuração. |
| `computer_control`, `digitar_na_tela`, `tela_visao` | Parcial | Mouse, teclado, leitura dos controles, acionamento de botões e abas. O preenchimento verifica o valor de um campo nomeado em uma janela específica. Uma análise visual sob pedido descreve uma janela indicada ou imagem pessoal com Gemini; a captura é enviada ao serviço somente nesse pedido. |
| `desktop`, `file_controller`, `lixeira`, `organizar_pasta`, `desfazer` | Parcial | Busca, leitura, criação, cópia, movimentação, organização com prévia, lixeira e restauração nas pastas pessoais. Desfazer cobre a organização. Aplica uma imagem local como papel de parede. O desfazer genérico continua pendente. |
| `screen_processor`, `file_processor`, `editar_video` | Parcial | Captura de tela, OCR do Windows, resumo local do texto visível, leitura de texto em PDF e Word, conversão de imagem para PNG, extração de áudio MP3 e do primeiro quadro. PDFs digitalizados ainda exigem OCR; a edição de uma sequência de cenas continua pendente. |
| `web_search`, `youtube_video`, `flight_finder`, `globo` | Parcial | Pesquisa web, YouTube, Maps e Google Voos, além da abertura do Google Earth. A Ollie resume sob pedido vídeos públicos do YouTube por link via Gemini. Relatórios de tarifas e passeio geográfico narrado continuam pendentes. |
| `reminder`, `weather_report`, `proactive` | Existente | Agenda, despertador, tarefas, clima e intervenções conforme a política de autonomia da Ollie. A detecção de hábitos e o fluxo de sugestões usam os agentes próprios. |
| `receitas_pc`, `narrador_pc` | Parcial | Cenários, macros, rotinas e leitura de respostas por voz. A narração de cada passo de uma tarefa visual e as receitas específicas de cada site continuam pendentes. |
| `whatsapp_bridge`, `send_message` e o subsistema `secretaria` | Integrada e em validação | Rascunhos revisáveis, escolha de conta e secretária com áudio bidirecional em sessão própria do WhatsApp Web. O usuário confirmou que a Ollie atendeu uma chamada; os modos, os recados e a apresentação ainda precisam de mais testes em chamadas reais. |
| `code_helper`, `cowork`, `dev_agent`, `codex_remote`, `tarefa_comando` | Parcial | A IA local explica código e resume textos. A Ollie pode rodar sob pedido as suítes fixas de testes Python e desktop do próprio projeto e resumir o resultado. Edição autônoma de repositórios e trabalhador remoto continuam fora do fluxo. |
| `vision_control`, `webcam_ao_vivo` | Parcial | Abre a câmera do Windows. A análise contínua de vídeo e o controle do cursor por gestos de mão continuam pendentes. |
| `usar_computador`, `marcar_tela`, `desenhar_na_tela` | Parcial | Comandos explícitos sobre controles, marcação de palavras reconhecidas em uma captura, abertura do Paint e desenho dos contornos de uma foto. Tarefas curtas com dois ou três passos explícitos agora conferem cada ação antes da próxima. Planejamento visual livre e desenho em um editor continuam pendentes. |
| `game_updater`, `acessos` | Parcial | Abre os downloads do Steam e o Gerenciador de Credenciais do Windows. A atualização de jogos de várias lojas e o uso de credenciais por um agente continuam pendentes. |

## Por que o controle era diferente

O chat e a voz do Ollie Desk verificavam o WebSocket antes de aceitar o pedido. Um comando de PC podia sair do desktop, entrar no backend, voltar ao mesmo PC e aguardar uma confirmação. O JARVIS reconhece diversas ordens no processo local. A Ollie passou a reconhecer uma lista de pedidos explícitos diretamente no desktop e usa os executores existentes quando a ação já estava implementada.

O monitor do desktop também iniciava um Python para coletar um snapshot completo a cada ciclo de três segundos. Agora coleta CPU e memória no processo nativo e consulta o mixer somente quando identifica o processo do VoiceMeeter Banana.

O acionamento por voz também trazia a janela da própria Ollie para a frente. Isso mudava o alvo de pedidos como “leia o texto da tela”. Agora é possível mantê-la em segundo plano pela bandeja do Windows e chamá-la com a escuta habilitada. O botão da bandeja traz a janela de volta.

## Exemplos no computador

| Pedido | Resultado |
|---|---|
| Que horas são? | Resposta pelo relógio do Windows. |
| Como está o PC? | Medições reais de CPU, memória e disco. |
| Abra as configurações de som | Abre o painel do Windows. |
| Reabra a aba fechada | Envia o atalho ao navegador em foco após verificar a janela. |
| Leia o texto da imagem “Recibo.jpg” em Downloads | Executa OCR local. |
| Resuma o texto da tela | Reconhece o texto e o resume pelo modelo Ollama configurado. |
| Preencha o campo “Observação” da janela “Cadastro” com “Retornar amanhã” | Localiza o controle nomeado e verifica o preenchimento. |
| Extraia o áudio de clipe.mp4 em Downloads | Cria clipe-audio.mp3 junto ao vídeo. |
| Salve o primeiro quadro de clipe.mp4 em Downloads | Cria clipe-quadro.png junto ao vídeo. |
| Explique este código: print(2 + 3) | Consulta o modelo local configurado para explicação. |
| Comandos locais | Mostra exemplos no chat. |

Em **Mensagens → WhatsApp**, a sessão atual usa o navegador padrão. As opções pessoal e Business usam diretórios distintos do Edge em `%LOCALAPPDATA%\Ollie\WhatsApp`. A secretária usa uma sessão própria e exige um vínculo por QR. A escolha determina também em qual perfil um rascunho será aberto.

Para abrir o desktop durante o desenvolvimento sem CMD visível, execute `Abrir Ollie.vbs`. O lançador sobe o Vite local na porta 1420 e abre o executável. `Abrir Ollie.bat` chama o mesmo lançador, mas pode mostrar brevemente o console do próprio BAT.

## Verificação

O desktop foi aberto com o WebSocket apontando para uma porta indisponível. Um pedido digitado na interface retornou as medições reais do computador. A tela de Mensagens apresentou o seletor de conta. O preenchimento foi testado em um formulário isolado do Windows com leitura de volta. Uma imagem de texto conhecido foi reconhecida pelo OCR real. FFmpeg gerou áudio e quadro de um clipe sintético e a IA local respondeu com o modelo configurado. Depois, uma chamada real foi atendida pela secretária e recados foram gravados; a apresentação foi alterada para Ollie e ainda precisa de confirmação numa nova chamada.

Em três execuções consecutivas do helper para “status do PC”, com o mesmo Python e o mesmo computador, a mediana passou de 784 ms para 409 ms ao retirar a carga de módulos de áudio e automação da consulta. A medição inclui a amostragem da CPU de 200 ms e exclui transcrição e reprodução por voz.
