import json
from unittest.mock import AsyncMock
import pytest

from agentes.agente_reflexo import AgenteReflexo
from api.websocket import central_alertas
from core.evento import EventoCanonico
from core.tipos import CategoriaEvento, OrigemEvento
from servicos import ordens_audio
from servicos.controle_audio import ArquivoEstadoAudio, ControleAudio, ConfigAudio
from servicos.resultado_audio import resultado_audio_valido


class Mixer:
    def __init__(self):
        self.parametros = {'Bus[0].Gain': -3, 'Strip[1].Mute': 0,
                           'Strip[3].A3': 1, 'Strip[3].B1': 1, 'Strip[4].A1': 1}
        self.escritas = []

    def ler(self, parametro):
        return self.parametros.get(parametro, 0)

    def ler_texto(self, parametro):
        return self.parametros.get(parametro, '')

    def escrever(self, parametro, valor):
        self.escritas.append((parametro, valor))
        self.parametros[parametro] = valor

    def confirmar(self, valores):
        assert all((self.ler_texto(p) if isinstance(v, str) else self.ler(p)) == v for p, v in valores.items())


def comando(texto):
    return EventoCanonico(categoria=CategoriaEvento.SISTEMA_COMANDO_USUARIO, origem=OrigemEvento.PC,
                          pacote='pc.chat', payload={'texto': texto})


@pytest.fixture(autouse=True)
def isolar_dialogo(monkeypatch):
    for atributo in ('_PENDENTES', '_ULTIMO_PEDIDO', '_ULTIMO_ALVO'):
        monkeypatch.setattr(ordens_audio, atributo, {})


@pytest.fixture
def desk_audio(monkeypatch, tmp_path):
    mixer = Mixer()
    estado = ArquivoEstadoAudio(tmp_path)
    executor = ControleAudio(mixer, estado=estado, config=ConfigAudio())

    async def enviar(mensagem, *, mixer_explicito):
        assert mixer_explicito
        retorno = {'audio': executor.executar(json.loads(mensagem['parametro']))}
        assert resultado_audio_valido(retorno)
        return {'status': 'concluido', 'resultado': retorno}

    responder = AsyncMock()
    monkeypatch.setattr(central_alertas, 'enviar_comando_pc', enviar)
    monkeypatch.setattr(ordens_audio, 'responder_pedido', responder)
    return mixer, estado, responder


async def test_comando_composto_e_continuacao_chegam_ao_mixer_sem_repetir_ajuste(monkeypatch, tmp_path):
    mixer = Mixer()
    executor = ControleAudio(mixer, estado=ArquivoEstadoAudio(tmp_path), config=ConfigAudio())

    async def enviar(mensagem, *, mixer_explicito):
        assert mixer_explicito and mensagem['comando'] == 'audio_controle'
        retorno = {'audio': executor.executar(json.loads(mensagem['parametro']))}
        assert resultado_audio_valido(retorno)
        return {'status': 'concluido', 'resultado': retorno}

    monkeypatch.setattr(central_alertas, 'enviar_comando_pc', enviar)
    responder = AsyncMock()
    monkeypatch.setattr(ordens_audio, 'responder_pedido', responder)
    monkeypatch.setattr(ordens_audio, '_ULTIMO_ALVO', {})
    reflexo = AgenteReflexo()
    evento = comando('Mute o canal dois e abaixe a saída A1 em três dB no Voicemeeter')
    await reflexo.processar(evento)
    await reflexo.processar(evento)
    assert mixer.escritas == [('Strip[1].Mute', 1), ('Bus[0].Gain', -6)]
    await reflexo.processar(comando('Agora sobe mais dois dB'))
    assert mixer.escritas[-1] == ('Bus[0].Gain', -4)
    assert 'saída A1 ficou em -4 dB' in responder.await_args.args[1]


async def test_mixer_nao_executa_primeira_etapa_se_segunda_e_invalida(monkeypatch):
    enviar = AsyncMock()
    monkeypatch.setattr(central_alertas, 'enviar_comando_pc', enviar)
    monkeypatch.setattr(ordens_audio, 'responder_pedido', AsyncMock())
    assert await ordens_audio.encaminhar_audio(comando('Mute o canal dois e defina A1 para 90 dB no Voicemeeter'))
    enviar.assert_not_awaited()


async def test_mixer_estruturado_exige_fluxo_explicito_de_voz_ou_chat():
    resultado = await central_alertas.enviar_comando_pc({'comando': 'audio_controle',
        'parametro': json.dumps({'id_comando': 'teste', 'operacao': 'mudo_mixer', 'alvo': 'A1', 'valor': 1})})
    assert resultado['status'] == 'erro'


def test_consulta_entende_ordinais_comuns_na_transcricao():
    assert ordens_audio.interpretar_audio('Mostre a primeira saída do Voicemeeter') == {
        'operacao': 'ler_mixer', 'alvo': 'A1'}
    assert ordens_audio.interpretar_audio('mostre também o estado da segunda saída do Voicemeeter') == {
        'operacao': 'ler_mixer', 'alvo': 'A2'}


async def test_pedido_da_imagem_troca_so_a_saida_fisica_e_preserva_rotas_virtuais(desk_audio):
    mixer, _, responder = desk_audio
    await AgenteReflexo().processar(comando('O Voiceemeter input coloque ele para sair no A1 que é o fone'))
    assert mixer.escritas == [('Strip[3].A1', 1), ('Strip[3].A3', 0)]
    assert mixer.ler('Strip[3].B1') == mixer.ler('Strip[4].A1') == 1
    assert 'Principal está saindo por Fone (A1)' in responder.await_args.args[1]


async def test_falta_de_saida_pede_nome_e_sim_nao_confirma_rota(desk_audio):
    mixer, _, responder = desk_audio
    reflexo = AgenteReflexo()
    await reflexo.processar(comando('Mude onde sai o Principal'))
    await reflexo.processar(comando('Sim'))
    assert not mixer.escritas
    assert 'Qual saída' in responder.await_args.args[1] and responder.await_args.kwargs['pergunta']
    await reflexo.processar(comando('fone'))
    assert mixer.escritas == [('Strip[3].A1', 1), ('Strip[3].A3', 0)]


async def test_apelido_e_confirmado_no_mixer_e_resolvido_do_catalogo(desk_audio):
    mixer, estado, responder = desk_audio
    reflexo = AgenteReflexo()
    await reflexo.processar(comando('Apelide o Voicemeeter AUX de Áudio Jogo'))
    assert mixer.ler_texto('Strip[4].Label') == 'Áudio Jogo'
    assert estado.ler().apelidos_mixer == {'ENTRADA5': 'Áudio Jogo'}
    mixer.parametros['Strip[4].Label'] = ''  # O mixer pode recarregar o perfil antigo.
    await reflexo.processar(comando('Mova o Áudio Jogo para o Echo Dot'))
    await reflexo.processar(comando('Ligue o Áudio Jogo também no fone'))
    assert mixer.ler('Strip[4].A1') == mixer.ler('Strip[4].A2') == 1
    assert mixer.ler('Strip[3].A3') == 1
    await reflexo.processar(comando('Quais são os canais do Voicemeeter?'))
    assert 'Áudio Jogo (Voicemeeter AUX Input)' in responder.await_args.args[1]


async def test_apelidos_nao_podem_usar_codigo_de_outro_canal_por_extenso(desk_audio):
    mixer, estado, responder = desk_audio
    reflexo = AgenteReflexo()
    await reflexo.processar(comando('Apelide o Voicemeeter AUX de Canal Dois'))
    assert not mixer.escritas and not estado.ler().apelidos_mixer
    assert 'já pertence a outro canal' in responder.await_args.args[1]
    await reflexo.processar(comando('Apelide o Voicemeeter AUX de Jogo Dois'))
    await reflexo.processar(comando('Mova o Jogo 2 para o Echo Dot'))
    assert mixer.ler('Strip[4].A2') == 1 and mixer.ler('Strip[4].A1') == 0

@pytest.mark.parametrize(("texto", "comandos"), [
    ("Mude o segundo canal do Pc para o fone, abra o Spotify e me diga se as duas ações funcionaram",
     ["audio_controle", "abrir_app"]),
    ("Mude o segundo canal para a o fone, depois abra o Spotify e toque alguma coisa e me diga se as duas ações funcionaram",
     ["audio_controle", "abrir_app", "retomar_player"]),
])
async def test_sequencia_da_imagem_no_celular(monkeypatch, desk_audio, texto, comandos):
    mixer, _, responder = desk_audio
    executar_mixer = central_alertas.enviar_comando_pc
    recebidos = []

    async def enviar(mensagem, **kwargs):
        recebidos.append(mensagem["comando"])
        if mensagem["comando"] == "audio_controle":
            return await executar_mixer(mensagem, **kwargs)
        assert mixer.ler("Strip[1].A1") == 1
        assert mensagem["parametro"] == "spotify"
        return {"status": "concluido", "resultado": {"primeiro_plano": True}}

    monkeypatch.setattr(central_alertas, "enviar_comando_pc", enviar)
    evento = comando(texto).clonar(origem=OrigemEvento.ANDROID, metadados={"dispositivo_origem": "MOBILE"})
    await AgenteReflexo().processar(evento)
    assert recebidos == comandos
    assert "canal 2" in responder.await_args.args[1]
    assert "Spotify no PC" in responder.await_args.args[1]
    assert not responder.await_args.kwargs.get("pergunta")


async def test_spotify_aguarda_confirmacao_do_mixer(monkeypatch):
    enviar = AsyncMock(return_value={"status": "concluido", "resultado": {"audio": {"status": "concluido"}}})
    responder = AsyncMock()
    monkeypatch.setattr(central_alertas, "enviar_comando_pc", enviar)
    monkeypatch.setattr(ordens_audio, "responder_pedido", responder)
    await AgenteReflexo().processar(comando("Mude o segundo canal para o fone e abra o Spotify"))
    enviar.assert_awaited_once()
    assert "confirmação completa" in responder.await_args.args[1]

@pytest.mark.parametrize(("texto", "app", "entrada", "rota"), [
    ("Mude o som pra TV", "sistema", "ENTRADA4", "A3"),
    ("Mude o som do Spotify para o fone", "spotify", "ENTRADA5", "A1"),
    ("Mude o som do Google Chrome para o Echo Dot", "chrome", "ENTRADA5", "A2"),
])
async def test_move_som_por_destino_sem_saber_canal(monkeypatch, desk_audio, texto, app, entrada, rota):
    from servicos import origem_audio_pc
    mixer, _, responder = desk_audio

    def descobrir(origem):
        assert origem == app
        return entrada, ""

    monkeypatch.setattr(origem_audio_pc, "descobrir_entrada", descobrir)
    await AgenteReflexo().processar(comando(texto))
    canal = int(entrada[-1]) - 1
    assert [saida for saida in ("A1", "A2", "A3") if mixer.ler(f"Strip[{canal}].{saida}")] == [rota]
    assert f"({rota})" in responder.await_args.args[1]


async def test_som_de_app_compartilhado_nao_move_os_outros(monkeypatch, desk_audio):
    from servicos import origem_audio_pc
    mixer, _, responder = desk_audio
    monkeypatch.setattr(origem_audio_pc, "descobrir_entrada", lambda app:
        origem_audio_pc.escolher_entrada(app, None, [("ENTRADA4", {"spotify", "chrome"})]))
    await AgenteReflexo().processar(comando("Mude o som do Spotify para a TV"))
    assert mixer.escritas == []
    assert "divide a mesma entrada" in responder.await_args.args[1]

async def test_descobre_aux_para_dois_apps_sem_configuracao_fixa(monkeypatch, desk_audio):
    from servicos import origem_audio_pc
    mixer, _, responder = desk_audio
    sessoes = [("ENTRADA4", {"chrome"}), ("ENTRADA5", {"spotify", "discord"})]
    monkeypatch.setattr(origem_audio_pc, "descobrir_entrada",
                        lambda app: origem_audio_pc.escolher_entrada(app, "ENTRADA4", sessoes))
    await AgenteReflexo().processar(comando("Mude o som do Spotify e do Discord para a TV"))
    assert mixer.ler("Strip[4].A3") == 1
    assert all(not campo.startswith("Strip[3]") for campo, _ in mixer.escritas)
    assert "Spotify e Discord" in responder.await_args.args[1]

@pytest.mark.parametrize("texto", [
    "Mude o auxiliar do PC para o fone",
    "Mude o canal auxiliar do PC para o fone",
    "Muito canal auxiliar do PC para o fone",
    "Mude o canal auxiliar do meu computador pro fone",
])
async def test_auxiliar_do_pc_em_pedido_falado_pelo_celular(desk_audio, texto):
    mixer, _, responder = desk_audio
    mixer.parametros["Strip[4].A1"] = 0
    mixer.parametros["Strip[4].A3"] = 1
    evento = comando(texto).clonar(origem=OrigemEvento.ANDROID,
                                   metadados={"dispositivo_origem": "MOBILE", "canal_origem": "voz"})
    await AgenteReflexo().processar(evento)
    assert mixer.escritas == [("Strip[4].A1", 1), ("Strip[4].A3", 0)]
    assert "Auxiliar" in responder.await_args.args[1]
    assert not responder.await_args.kwargs.get("pergunta")


@pytest.mark.parametrize("texto", [
    "Muito canal auxiliar do PC para o fone?",
    "Muito canal auxiliar para uma saída desconhecida",
    "Muito canal desconhecido para o fone",
])
def test_reparo_de_ditado_so_aceita_ordem_completa(texto):
    assert ordens_audio.interpretar_por_nome(texto) is None

@pytest.mark.parametrize("texto", [
    "Mude o som do Principal pra TV",
    "Pode jogar o som do Principal na TV?",
    "Principal pra TV",
    "Bota o Input principal na televisão",
])
async def test_principal_em_linguagem_casual(desk_audio, texto):
    mixer, _, responder = desk_audio
    mixer.parametros["Strip[3].A3"] = 0
    mixer.parametros["Strip[3].A1"] = 1
    evento = comando(texto).clonar(origem=OrigemEvento.ANDROID,
                                   metadados={"dispositivo_origem": "MOBILE", "canal_origem": "voz"})
    await AgenteReflexo().processar(evento)
    assert mixer.escritas == [("Strip[3].A3", 1), ("Strip[3].A1", 0)]
    assert "Principal" in responder.await_args.args[1]
    assert not responder.await_args.kwargs.get("pergunta")


@pytest.mark.parametrize(("texto", "operacao", "valor"), [
    ("Deixa o Principal no mudo", "mudo_mixer", 1),
    ("Tira o Principal do mudo", "mudo_mixer", 0),
    ("Abaixa um pouco o volume do Principal", "ajustar_ganho_mixer", -2),
    ("Sobe o volume do Auxiliar um pouco", "ajustar_ganho_mixer", 2),
    ("Onde está saindo o Principal do PC?", "ler_mixer", None),
])
def test_controles_casuais_do_mixer(texto, operacao, valor):
    interpretacao = ordens_audio.interpretar_por_nome(texto)
    assert interpretacao["operacao"] == operacao
    assert interpretacao.get("valor") == valor


async def test_adiciona_e_remove_rota_sem_mexer_nas_outras(desk_audio):
    mixer, _, _ = desk_audio
    mixer.parametros["Strip[3].A3"] = 0
    mixer.parametros["Strip[3].A1"] = 1
    agente = AgenteReflexo()
    await agente.processar(comando("Adicione a TV no Principal"))
    await agente.processar(comando("Tire o Principal da TV"))
    assert mixer.escritas == [("Strip[3].A3", 1), ("Strip[3].A3", 0)]
    assert mixer.ler("Strip[3].A1") == 1
