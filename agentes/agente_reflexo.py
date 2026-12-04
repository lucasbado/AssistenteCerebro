"""
agentes/agente_reflexo.py

Camada 2: Reflexo de Notificações.

Este agente tem uma única responsabilidade: analisar eventos de NOTIFICACAO
e decidir se eles são simples o suficiente para serem descartados ou se são
complexos (contêm texto) e devem ser escalados para a camada de Raciocínio (LLM).
"""

import logging

from core.evento import EventoCanonico
from core.tipos import TipoAcao, CategoriaEvento
from core.kernel import kernel

logger = logging.getLogger(__name__)

class AgenteReflexo:
    def __init__(self, turnos_chat=None):
        self.turnos_chat = turnos_chat

    async def processar(self, evento: EventoCanonico):
        # 🌟 NOVO: Comandos diretos do usuário são sempre complexos (merecem LLM)
        if evento.categoria == CategoriaEvento.SISTEMA_COMANDO_USUARIO:
            if self.turnos_chat is not None:
                self.turnos_chat.registrar(evento)
            from servicos.datas_agenda import intencao_agenda, data_importante, continua_rascunho
            from servicos.agenda import agenda
            from servicos.roteamento_pedidos import dispositivo_origem
            texto = str(evento.payload.get('texto', ''))
            from servicos.ordens_audio import encaminhar_audio
            if await encaminhar_audio(evento):
                return
            from servicos.clima_atual import responder_clima_atual
            if await responder_clima_atual(evento):
                return
            from servicos.ordens_pc import encaminhar_ordem_pc
            if await encaminhar_ordem_pc(evento):
                return
            from servicos.controle_casa import controle_casa
            ajuste_luz = controle_casa.interpretar(texto)
            if ajuste_luz and ajuste_luz.get("ajuste"):
                await kernel.publicar(evento.clonar(
                    categoria=CategoriaEvento.CASA_ACAO_SOLICITADA, payload=ajuste_luz))
                return
            from servicos.controle_celular import interpretar_controle
            from servicos.dialogo_controles import dialogo_controles
            if dialogo_controles.continua(dispositivo_origem(evento), texto) or interpretar_controle(dialogo_controles.resolver(dispositivo_origem(evento), texto), dispositivo_origem(evento), evento.timestamp):
                await kernel.publicar(evento.clonar(categoria=CategoriaEvento.CELULAR_ACAO_SOLICITADA))
                return
            from servicos.mensagens import pedido_mensagens
            if pedido_mensagens(texto):
                await kernel.publicar(evento.clonar(categoria=CategoriaEvento.MENSAGEM_SOLICITADA))
                return
            from servicos.conversa import pedido_de_explicacao
            if pedido_de_explicacao(texto):
                # Uma dúvida nova não preenche um rascunho pendente de tarefa/agenda.
                await kernel.publicar(evento.clonar(acao=TipoAcao.EVENTO_COMPLEXO))
                return
            from servicos.linguagem_tarefas import interpretar_tarefa, continua_tarefa
            from servicos.tarefas import tarefas
            contexto_tarefa = None
            try:
                contexto_tarefa = await tarefas.contexto(dispositivo_origem(evento))
            except Exception:
                logger.warning('Tarefas indisponíveis para consultar continuação')
            if interpretar_tarefa(texto) or (not intencao_agenda(texto) and continua_tarefa(texto, contexto_tarefa)):
                await kernel.publicar(evento.clonar(categoria=CategoriaEvento.TAREFA_SOLICITADA))
                return
            intencao = intencao_agenda(texto)
            try:
                rascunho = await agenda.rascunho(dispositivo_origem(evento))
            except Exception:
                rascunho = None
                logger.warning('Agenda indisponível para consultar continuação')
            if intencao or data_importante(texto) or continua_rascunho(texto, rascunho):
                await kernel.publicar(evento.clonar(categoria=CategoriaEvento.AGENDA_SOLICITADA))
                return
            pedido_casa = ajuste_luz
            if pedido_casa:
                await kernel.publicar(evento.clonar(
                    categoria=CategoriaEvento.CASA_ACAO_SOLICITADA, payload=pedido_casa))
                return
            from servicos.roteamento_pedidos import destino_explicito
            from servicos.interpretacao_celular import precisa_apps
            if precisa_apps(texto) and (destino_explicito(texto) == 'MOBILE' or (dispositivo_origem(evento) == 'MOBILE' and destino_explicito(texto) != 'PC')):
                await kernel.publicar(evento.clonar(categoria=CategoriaEvento.CELULAR_ACAO_SOLICITADA))
                return
            logger.info(f"💬 [Reflexo] Comando do usuário recebido. Elevando para complexo.")
            await kernel.publicar(evento.clonar(acao=TipoAcao.EVENTO_COMPLEXO))
            return

        # O filtro do Kernel já garante que este agente só recebe eventos de NOTIFICACAO.
        remetente = evento.payload.get("titulo", "")
        texto = evento.payload.get("texto", "")

        if not remetente:
            logger.debug(f"[Reflexo] Ignorando notificação sem remetente: {evento.id[:8]}")
            return
            
        # 🛡️ FILTRO DE RELEVÂNCIA: Descartar o que claramente é lixo ou aviso técnico
        blacklist = ["whatsapp web", "procurando", "sincronizando", "backup", "conectado", "carregando"]
        if any(term in remetente.lower() or term in texto.lower() for term in blacklist):
            logger.info(f"🔇 [Reflexo] Notificação filtrada por blacklist: {remetente}")
            return

        # A filosofia do sistema é clara: se um evento é complexo, ele deve
        # ser analisado pelo "córtex" (LLM). Uma notificação com texto é, por
        # definição, complexa. Este agente, como um "reflexo", não deve tentar
        # interpretá-la. Essa responsabilidade foi delegada ao AgenteMemoriaTrabalho,
        # que agrupa as mensagens para dar contexto à IA antes de escalar.
        if texto:
            # Ação para notificações com texto agora é do AgenteMemoriaTrabalho.
            # Simplesmente retornamos para que o AgenteReflexo não faça nada,
            # pois o AgenteMemoriaTrabalho já está cuidando deste evento em paralelo.
            return 
        else:
            # Se não há texto, não há o que a LLM interpretar. O agente de reflexo
            # termina sua análise aqui. Não há ação a ser tomada.
            logger.debug(f"✅ [Reflexo] Notificação de '{remetente}' sem texto. Nenhuma ação necessária. Evento: {evento.id[:8]}")
