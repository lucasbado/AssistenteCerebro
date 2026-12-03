"""Ponte local do Tauri: comandos fixos e argumentos tratados como dados."""
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

def executar(comando, parametro, service=None):
    if comando == 'verificar_ollie':
        from servicos.verificacao_ollie import executar as verificar_ollie
        return verificar_ollie()
    if comando == 'resumir_youtube':
        from servicos.video_youtube import executar as resumir_youtube
        return resumir_youtube(parametro)
    if comando in {'visao_janela', 'visao_imagem'}:
        from servicos.visao_desktop import executar as executar_visao
        return executar_visao(comando, parametro)
    if comando == 'tarefa_visual':
        from servicos.tarefa_visual import executar as executar_tarefa_visual
        return executar_tarefa_visual(json.loads(parametro))
    if comando == 'secretaria_chamada':
        from servicos.secretaria.controle import executar as executar_secretaria
        return executar_secretaria(json.loads(parametro))
    if comando == 'snapshot_mixer':
        from servicos.monitor_mixer import snapshot_mixer
        return snapshot_mixer()
    if comando == 'abrir_conta_whatsapp':
        from servicos.contas_whatsapp import abrir_conta
        return abrir_conta(json.loads(parametro))
    if comando == 'preencher_campo':
        from servicos.interface_pc import preencher_campo
        dados = json.loads(parametro)
        return preencher_campo(dados['janela'], dados['nome'], dados['texto'])
    if comando == 'marcar_texto_tela':
        from servicos.midia_desktop import marcar_texto_tela
        return marcar_texto_tela(parametro)
    if comando == 'texto_tela':
        from servicos.midia_desktop import ler_tela
        return ler_tela()
    if comando == 'utilitario_windows':
        import os
        alvos = {'camera': 'microsoft.windows.camera:', 'calculadora': 'calculator:',
                 'downloads_steam': 'steam://open/downloads', 'paint': 'ms-paint:',
                 'globo': 'https://earth.google.com/web/'}
        if parametro == 'credenciais':
            import subprocess
            controle = Path(os.environ['SystemRoot']) / 'System32' / 'control.exe'
            subprocess.Popen([str(controle), '/name', 'Microsoft.CredentialManager'])
            return {'status': 'abertura_solicitada'}
        if parametro not in alvos:
            raise ValueError('Utilitário desconhecido.')
        os.startfile(alvos[parametro])
        return {'status': 'ok'}
    if comando in {'imagem_png', 'extrair_audio', 'quadro_video', 'ler_imagem', 'desenho_imagem', 'papel_parede'}:
        from servicos.midia_desktop import executar_midia
        return executar_midia(comando, parametro)
    if comando == 'painel_windows':
        import os
        if parametro not in {'inicio', 'sound', 'display', 'bluetooth', 'network-wifi', 'network-status',
                            'notifications', 'storagesense', 'mousetouchpad', 'powersleep',
                            'privacy-microphone', 'privacy-webcam', 'windowsupdate'}:
            raise ValueError('Painel do Windows desconhecido.')
        os.startfile('ms-settings:' + ('' if parametro == 'inicio' else parametro))
        return {'status': 'ok'}
    if comando in {'consulta_desktop', 'ordem_desktop'}:
        from servicos.ordens_pc import interpretar_ordem_pc
        from servicos.respostas_acoes import resumir_resultados
        from servicos.ordens_pc import COMANDOS_JANELAS, COMANDOS_ARQUIVOS, COMANDOS_INTERFACE_EXPLICITOS
        from servicos.roteamento_pedidos import destino_explicito
        from servicos.inventario_pc import COMANDOS_INVENTARIO
        permitidos = COMANDOS_INVENTARIO | {'system_status', 'janela_ativa', 'listar_janelas', 'listar_arquivos'}
        if comando == 'ordem_desktop':
            permitidos = permitidos | COMANDOS_ARQUIVOS | COMANDOS_JANELAS | COMANDOS_INTERFACE_EXPLICITOS
        ordem = interpretar_ordem_pc(parametro)
        if not ordem or ordem[0] not in permitidos or destino_explicito(parametro) == 'MOBILE':
            raise ValueError('Indique a ação, o nome do arquivo ou da janela e o destino no PC.')
        acao, filtro = ordem
        resultado = executar(acao, filtro, service)
        return {'resposta': resumir_resultados([{'etapa': {'comando': acao, 'parametro': filtro},
                                                'status': 'concluido', 'resultado': resultado}])}
    if comando == 'audio_controle':
        from servicos.controle_audio import executar_audio
        return executar_audio(json.loads(parametro), service)
    if comando == "casa_acao":
        from servicos.home_assistant_service import home_assistant_service
        pedido = json.loads(parametro)
        return asyncio.run(home_assistant_service.controlar_luz_confirmada(pedido["acao"], pedido["entity_id"]))
    if comando == "ha_status":
        from servicos.home_assistant_service import home_assistant_service
        resultado = asyncio.run(home_assistant_service.verificar_conexao())
        if not resultado["conectado"]:
            raise RuntimeError("Home Assistant não está acessível/autenticado neste PC")
        return resultado
    if comando == "executar_cenario":
        from servicos.cenarios import ServicoCenarios
        return ServicoCenarios().executar(parametro)
    from servicos.inventario_pc import COMANDOS_INVENTARIO, consultar_programas
    if comando in COMANDOS_INVENTARIO:
        return consultar_programas(comando, parametro)
    if service is None and comando == 'system_status':
        from servicos.comandos_pc import medir_status_pc
        return {'sistema': medir_status_pc()}
    if service is None and comando in {'janela_ativa', 'listar_janelas'}:
        from servicos.foco_janelas import FocoJanelas, MAX_TITULO
        if not isinstance(parametro, str) or len(parametro) > MAX_TITULO or (comando == 'janela_ativa' and parametro):
            raise ValueError('Filtro de janelas inválido.')
        return FocoJanelas().observar(comando, parametro)
    if service is None and comando == 'listar_arquivos':
        from servicos.arquivos_pc import executar_arquivo
        return executar_arquivo(comando, parametro, None)
    if service is None:
        from servicos.pc_control_service import pc_control_service
        service = pc_control_service
    from servicos.comandos_pc import COMANDOS_COMPARTILHADOS, executar_compartilhado
    if comando == 'navegador_atalho':
        atalhos = {'nova_aba': ('ctrl', 't'), 'proxima_aba': ('ctrl', 'tab'),
                   'aba_anterior': ('ctrl', 'shift', 'tab'), 'reabrir_aba': ('ctrl', 'shift', 't'),
                   'voltar': ('alt', 'left'), 'avancar': ('alt', 'right'), 'atualizar': ('f5',),
                   'zoom_mais': ('ctrl', '+'), 'zoom_menos': ('ctrl', '-'), 'zoom_normal': ('ctrl', '0')}
        if parametro not in atalhos:
            raise ValueError('Atalho do navegador desconhecido.')
        service.atalho_navegador(atalhos[parametro])
        return {'status': 'ok'}
    if comando in COMANDOS_COMPARTILHADOS:
        return executar_compartilhado(comando, parametro, service)
    apps = {"vscode", "android_studio", "spotify", "discord", "lol", "chrome", "steam", "clone_hero"}
    if comando == "snapshot":
        return service.obter_estado_completo()
    if comando in {"abrir_app", "abrir_programa"} | apps:
        from servicos.sites_pc import resolver_site_pc
        site = resolver_site_pc(parametro or comando)
        if site:
            resultado = service.abrir_url(site)
        else:
            resultado = service.abrir_app(parametro or comando)
        if resultado is False:
            raise RuntimeError("Aplicativo não pôde ser aberto")
        return resultado if isinstance(resultado, dict) else {"status": "ok"}
    elif comando in {"pesquisa_google", "web_search", "pesquisar"}:
        from servicos.buscas_web import url_busca
        resultado = service.abrir_url(url_busca(parametro))
        return resultado if isinstance(resultado, dict) else {"status": "ok"}
    elif comando in {"abrir_url", "open_url"}:
        from servicos.sites_pc import resolver_site_pc
        parametro = resolver_site_pc(parametro) or parametro
        parsed = urlparse(parametro)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("URL HTTP(S) inválida")
        resultado = service.abrir_url(parametro)
        return resultado if isinstance(resultado, dict) else {"status": "ok"}
    elif comando == "inicializar_hardware":
        service.inicializar()
    elif comando == "mutar_mic":
        service.inicializar()
        service.mutar_mic()
    elif comando == "spotify_play":
        service.inicializar()
        service.tocar_spotify(parametro)
    elif comando == "volume_sistema":
        valor = int(parametro)
        if not 0 <= valor <= 100:
            raise ValueError("Volume deve estar entre 0 e 100")
        service.inicializar()
        if service.set_system_volume(valor) is False:
            raise RuntimeError("Controle de volume indisponível")
    elif comando == "voicemeeter":
        chave, valor = parametro.split("=", 1)
        service.inicializar()
        service.set_vm_param(chave.strip(), valor.strip())
    elif comando == "volume_canal":
        canal, valor = parametro.split(",", 1) if "," in parametro else ("3", parametro)
        service.inicializar()
        service.set_gain(int(canal), float(valor))
    elif comando == "ciclar_saida":
        service.inicializar()
        service.ciclar_saida(int(parametro or 3))
    elif comando == "estudar_pc":
        return service.mapear_estrutura_usuario()
    elif comando in {"ligar_luz", "desligar_luz", "toggle_luz"}:
        from servicos.home_assistant_service import home_assistant_service
        if not asyncio.run(getattr(home_assistant_service, comando)(parametro or "light.yeelink_color5_027d_light")):
            raise RuntimeError("Home Assistant não confirmou o comando")
    else:
        raise ValueError(f"Comando não permitido: {comando}")
    return {"status": "ok"}

if __name__ == "__main__":
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        comando, parametro = sys.argv[1:3]
        resultado = executar(comando, parametro)
        print(json.dumps(resultado, ensure_ascii=True, default=str))
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
