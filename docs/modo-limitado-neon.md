# Ollie com a cota de banco esgotada

Em 26/10/2026, a Neon informou `You've used all of your monthly compute allowance
for this project`. O deploy falhava antes de iniciar a API, em `inicializar_banco`.
É a cota de processamento do PostgreSQL, independente dos limites de Groq ou
Cloudflare Workers AI. O usuário escolheu manter os controles em modo limitado.

## Recuperação sem trocar a memória

O servidor tenta inicializar o banco configurado. Se o provedor retornar
a recusa explícita `Your account or project has exceeded the quota`, inicia a
composição de controles. Falhas temporárias de conexão também mantêm os controles
ativos. Erros de senha, schema ou migração na inicialização continuam interrompendo
o startup.

Também é possível usar `OLLIE_MODO_LIMITADO=true` no Render. Nesse caso, nem a
conexão inicial é tentada. Isso permite manter o serviço funcionando sem acordar
o banco enquanto a cota não renova. Não é necessário definir essa variável para
a recuperação automática da recusa de cota mostrada nos logs.

O modo usa a mesma autenticação HTTP/WebSocket. Não substitui `DATABASE_URL`,
não cria SQLite alternativo, não apaga tabelas e não altera o banco remoto.
Os controles em andamento e suas confirmações são transitórios, como antes.
Novos pedidos não passam a formar uma memória paralela.

## O que continua disponível

- Comandos explícitos para lanterna, volume, brilho, som, painéis, navegação,
  despertador, timer e revisão de mensagem no celular.
- Abrir apps, sites e buscas conhecidas, respeitando o dispositivo de origem
  e o destino dito pelo usuário; planos de abertura/iluminação já reconhecidos.
- Consultar e controlar a iluminação pela ponte do PC ou celular com HA configurado.
- Controles diretos do PC via HTTP/WebSocket e vínculos já configurados dos botões.
- Reconhecimento de voz no cliente e síntese da resposta pelo endpoint de voz.

Exemplos: “ligue a lanterna”, “apague a luz”, “abra HBO Max no PC” e “crie um timer
de 5 minutos”. A atualização de [interpretação de controles](intencao-controles-celular.md)
acrescenta pedidos livres e conversa pontual por IA, sem consultar a Neon.
Somente pedidos que dependem de persistência recebem o aviso de indisponibilidade.

## O que fica pausado

Agenda da Ollie, tarefas, memória, histórico, revisão persistente de mensagens,
aprendizado, rotinas aprendidas, histórico de consumo de IA e verificadores periódicos do
banco não são iniciados. A criação de um despertador no Relógio Android continua
separada da agenda persistente da Ollie.

A tela inicial informa o modo limitado. Leituras de agenda e memória retornam
HTTP 503 com `codigo=persistencia_indisponivel`, em vez de listas vazias que
pareçam perda de dados. Gravações nesses recursos e feedback persistente também
são recusados. Sensores e notificações recebidos por `/eventos` não recebem
confirmação de armazenamento: retornam 503. Somente ordens diretas do usuário
seguem para o kernel nesse endpoint enquanto o modo está ativo.

`GET /health` retorna HTTP 200 para indicar que o serviço de controles está vivo,
com `modo=limitado`, `persistencia_disponivel=false` e o motivo. A rota de status
também informa `LIMITADO`. A política de abertura automática exposta ao cliente
é temporariamente restritiva; sua política salva no banco não é sobrescrita.

## Redução de desperdício no modo completo

- Fila de fatos: sondagem com espera progressiva de 5 segundos até 15 minutos
  quando vazia; falhas usam espera de 15 minutos. Uma fila com trabalho é drenada
  sem uma espera fixa entre cada tarefa. Inserções externas depois de uma longa
  ociosidade podem aguardar até o próximo ciclo; essa fila não é a de alarmes
  nem de lembretes pessoais.
- Sondagem vazia faz uma leitura, sem os dois UPDATEs e COMMIT anteriores.
- Limpeza de mensagens antigas passa de cada 30 segundos para uma vez por hora.
- Batidas internas `TICK_*` de agenda/tarefas/mensagens/rotinas deixam de gerar
  registros episódicos. Seus resultados e acontecimentos pessoais continuam
  arquivados. Nenhum registro antigo é apagado por esta alteração.

A revisão de novembro acrescenta agendamento pelo próximo prazo e invalidação
após commit para agenda, tarefas e rotinas temporais. Sem pendências, esse
agendador confere alterações externas uma vez por hora. Alterações feitas pela
API acordam o agendador imediatamente após a transação.

Para reduzir a transferência, a timeline filtra os tipos no SQL e devolve até
200 eventos. A análise de rotinas usa até 5.000 observações recentes, dentro
de 21 dias, e reutiliza a análise por seis horas. Aprovações e rejeições são
aplicadas na leitura atual do catálogo. O catálogo tem cache de até 60 segundos,
invalidado pelas gravações locais. O orçamento de IA usa SUM/GROUP BY no banco,
e o contexto textual não baixa embeddings binários.

## Voltar ao modo completo

Com a revisão de novembro, o backend tenta recuperar a persistência automaticamente.
Após recusa de cota, as tentativas começam em cinco minutos e aumentam até uma
por hora. Para conexão interrompida, a espera começa em 15 segundos e chega a
cinco minutos. Quando a inicialização do mesmo banco funciona, os agentes completos
são retomados. O kernel e os sockets permanecem ativos durante a troca.

`GET /health` informa `recuperacao_banco` com o número de tentativas e o próximo
horário em UTC. Se `OLLIE_MODO_LIMITADO=true` estiver configurado, a retomada
automática fica desativada até essa opção ser removida.

O painel de Ollie-Cell-Memory foi conferido em novembro de 2026. O projeto estava
pausado após consumir 5,51 GB de transferência de uma franquia de 5 GB. O painel
informava renovação em 1º de dezembro de 2026 às 00:00 UTC. A otimização de consultas
não altera essa cota já consumida.

O Neon documenta a cota mensal e a suspensão por consumo em
[planos](https://neon.com/docs/introduction/plans). A documentação sobre
[computes](https://neon.com/docs/manage/computes) explica como conexões e processos
de fundo frequentes podem impedir a suspensão por ociosidade.

## Validação

Os testes simulam a recusa de cota e proíbem qualquer criação de sessão SQL depois
do startup limitado. Cobrem autenticação, estado de saúde, home, recusas de
gravação, feedback e conversa completa com confirmações simuladas de celular, PC
e luzes. A suíte completa passou em 575 testes, com dois ignorados.

Após o usuário publicar o commit `fa2b3ab`, o Render retornou `/health` com
`modo=limitado` e `motivo=quota_banco_excedida`. PC, celular e pontes da casa
estavam conectados. A home mostrou o aviso e a agenda retornou 503.

Um pedido de volume passou pela API e pelo kernel até o executor Android real,
que confirmou a execução preservando o nível anterior do aparelho. Comandos
somente de leitura `snapshot` e `casa_acao` (`consultar`) também retornaram
`concluido` após execução no PC e consulta ao HA. Nenhum aplicativo foi aberto
por esses dois testes e o estado da lâmpada não foi alterado. A confirmação
subjetiva da chamada e da resposta em voz no celular foi solicitada ao usuário.
