import json
import os
import subprocess
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def test_busca_instalador_em_downloads_com_pedido_de_localizacao(tmp_path):
    nome = 'arduino-ide_2.3.10_Windows_64bit.exe'
    (tmp_path / nome).touch()
    ordem = interpretar_ordem_pc('Procure a ide o arduino em downloads e me mostre onde esta')
    assert ordem[0] == 'buscar_documentos'
    resultado = executar_arquivo(*ordem, service=None, pastas={'Downloads': tmp_path})
    assert resultado == {'arquivo': {'estado': 'encontrado', 'itens': [f'Downloads/{nome}']}}


@pytest.mark.parametrize(('texto', 'nome', 'diretorio'), [
    ('Pesquise o relatório de vendas em Documentos e me informe o caminho completo', 'relatorio-vendas_2026.pdf', False),
    ('Ache a pasta de projetos de eletrônica em Documentos, me mostre onde fica', 'Projetos de Eletrônica', True),
    ('Localize o instalador do navegador em Documentos e passe a localização', 'navegador_setup.exe', False),
])
def test_busca_local_reutilizavel(texto, nome, diretorio, tmp_path):
    item = tmp_path / nome
    item.mkdir() if diretorio else item.touch()
    ordem = interpretar_ordem_pc(texto)
    assert ordem[0] == 'buscar_documentos'
    assert executar_arquivo(*ordem, service=None, pastas={'Documentos': tmp_path}) == {
        'arquivo': {'estado': 'encontrado', 'itens': [f'Documentos/{nome}']}}

from scripts.pc_command import executar
from servicos.arquivos_pc import executar_arquivo, validar_resultado_arquivo
from servicos.confirmacao_pc import ConfirmacoesPC
from servicos.foco_janelas import FocoJanelas, Janela
from servicos.ordens_pc import interpretar_ordem_pc
from servicos.pc_control_service import PcControlService


@pytest.mark.parametrize(('pedido', 'janela'), [
    ('Liste os controles da janela Ollie', 'Ollie'),
    ('Mostre os controles da janela do WhatsApp', 'WhatsApp'),
    ('Liste os controles da janela ativa', ''),
])
def test_controles_identificam_janela_sem_incluir_a_palavra_janela(pedido, janela):
    assert interpretar_ordem_pc(pedido) == ('listar_controles', janela)


def test_criar_acrescentar_e_ler_texto_sem_sobrescrever(tmp_path):
    from servicos.respostas_acoes import resumir_resultados

    def executar_pedido(pedido):
        comando, parametro = interpretar_ordem_pc(pedido)
        resultado = executar_arquivo(comando, parametro, None, {'Downloads': tmp_path})
        assert validar_resultado_arquivo(comando, resultado)
        return comando, resultado

    assert executar_pedido('Crie o arquivo notas.txt em Downloads com o texto Primeira linha.')[1]['arquivo']['estado'] == 'arquivo_criado'
    assert executar_pedido('Crie o arquivo notas.txt em Downloads com o texto "outro"')[1]['arquivo']['estado'] == 'destino_existe'
    executar_pedido('Acrescente ao arquivo notas.txt em Downloads o texto Olá, segunda linha!')
    comando, resultado = executar_pedido('Leia o arquivo notas.txt em Downloads')
    assert resultado['arquivo']['texto'] == 'Primeira linha.\nOlá, segunda linha!'
    resposta = resumir_resultados([{'etapa': {'comando': comando}, 'status': 'concluido', 'resultado': resultado}])
    assert resposta.endswith(resultado['arquivo']['texto'])
    assert interpretar_ordem_pc('Mostre os arquivos em Downloads')[0] == 'listar_arquivos'


def test_leitura_corta_no_limite_de_caracteres_sem_romper_utf8(tmp_path):
    (tmp_path / 'longo.txt').write_text('😀' * 1300, encoding='utf-8-sig')
    comando, parametro = interpretar_ordem_pc('Mostre o conteúdo do arquivo longo.txt em Downloads')
    resultado = executar_arquivo(comando, parametro, None, {'Downloads': tmp_path})
    assert validar_resultado_arquivo(comando, resultado)
    assert resultado['arquivo']['texto'] == '😀' * 1200
    assert resultado['arquivo']['parcial'] is True


def test_leitura_word_e_pdf_sem_texto_selecionavel(tmp_path):
    from docx import Document
    from pypdf import PdfWriter

    word = Document()
    word.add_paragraph('Relatório de teste')
    word.add_table(rows=1, cols=2).rows[0].cells[0].text = 'Resultado'
    word.save(tmp_path / 'relatorio.docx')
    pdf = PdfWriter()
    pdf.add_blank_page(width=200, height=200)
    with (tmp_path / 'digitalizado.pdf').open('wb') as saida:
        pdf.write(saida)

    for nome, esperado in [('relatorio.docx', 'Relatório de teste'),
                           ('digitalizado.pdf', 'não tem texto selecionável')]:
        comando, parametro = interpretar_ordem_pc(f'Leia o arquivo {nome} em Downloads')
        resultado = executar_arquivo(comando, parametro, None, {'Downloads': tmp_path})
        assert validar_resultado_arquivo(comando, resultado)
        assert esperado in resultado['arquivo']['texto']


def test_operacoes_arquivo_preservam_conteudo_e_nao_sobrescrevem(tmp_path):
    downloads, documentos = tmp_path / 'downloads', tmp_path / 'docs'
    downloads.mkdir()
    documentos.mkdir()
    (downloads / 'notas.txt').write_text('conteúdo de teste', encoding='utf-8')
    pastas = {'Downloads': downloads, 'Documentos': documentos}

    def pedir(texto):
        ordem = interpretar_ordem_pc(texto)
        resultado = executar_arquivo(*ordem, service=None, pastas=pastas)
        assert validar_resultado_arquivo(ordem[0], resultado)
        return resultado['arquivo']['estado']

    assert pedir('Crie a pasta teste em Documentos') == 'pasta_criada'
    assert (documentos / 'teste').is_dir()
    assert pedir('Copie notas.txt de Downloads para Documentos') == 'copiado'
    assert (documentos / 'notas.txt').read_bytes() == (downloads / 'notas.txt').read_bytes()
    (documentos / 'notas.txt').write_text('preexistente', encoding='utf-8')
    assert pedir('Copie notas.txt de Downloads para Documentos') == 'destino_existe'
    assert (documentos / 'notas.txt').read_text(encoding='utf-8') == 'preexistente'
    assert pedir('Compacte notas.txt em Downloads') == 'compactado'
    with zipfile.ZipFile(downloads / 'notas.txt.zip') as arquivo:
        assert arquivo.namelist() == ['notas.txt']
        assert arquivo.read('notas.txt') == (downloads / 'notas.txt').read_bytes()
    assert not list(downloads.glob('.ollie-*'))
    assert not list(documentos.glob('.ollie-*'))


@pytest.mark.skipif(os.name != 'nt', reason='Executor de mudança de caminho do Windows')
def test_mover_e_renomear_no_windows_sem_sobrescrever(tmp_path):
    downloads, documentos = tmp_path / 'downloads', tmp_path / 'docs'
    downloads.mkdir()
    documentos.mkdir()
    (downloads / 'notas.txt').write_text('teste', encoding='utf-8')
    pastas = {'Downloads': downloads, 'Documentos': documentos}
    for texto, estado in [('Mova notas.txt de Downloads para Documentos', 'movido'),
                          ('Renomeie notas.txt em Documentos para arquivo final.txt', 'renomeado')]:
        ordem = interpretar_ordem_pc(texto)
        assert executar_arquivo(*ordem, service=None, pastas=pastas)['arquivo']['estado'] == estado
    assert not (downloads / 'notas.txt').exists()
    assert not (documentos / 'notas.txt').exists()
    assert (documentos / 'arquivo final.txt').read_text(encoding='utf-8') == 'teste'
    with pytest.raises(ValueError):
        interpretar_ordem_pc('Renomeie arquivo final.txt em Documentos para ../fora.txt')


def test_ordem_composta_de_arquivo_com_destino_explicito():
    comando, parametro = interpretar_ordem_pc('Ache o PDF de teste em Downloads, abra no PC e me diga se abriu.')
    assert comando == 'abrir_arquivo'
    assert json.loads(parametro) == {'pasta': 'Downloads', 'extensao': '.pdf', 'nome': 'teste'}
    assert interpretar_ordem_pc('Não abra o arquivo teste.pdf') is None
    assert interpretar_ordem_pc('Procure o PDF de teste no Google') is None
    assert interpretar_ordem_pc('Abra YouTube no PC') is None


@pytest.mark.skipif(os.name != 'nt', reason='Executor Windows')
def test_organizacao_exige_previa_e_desfaz_sem_sobrescrever(tmp_path):
    from servicos.organizacao_pc import executar_organizacao

    pasta = tmp_path / 'Downloads'
    pasta.mkdir()
    (pasta / 'notas.txt').write_text('notas', encoding='utf-8')
    (pasta / 'foto.jpg').write_bytes(b'foto')
    (pasta / 'livre.bin').touch()

    def pedir(texto):
        comando, _ = interpretar_ordem_pc(texto)
        resultado = executar_organizacao(comando, pasta, 'Downloads', tmp_path / 'diario')
        assert validar_resultado_arquivo(comando, resultado)
        return resultado['arquivo']['estado']

    assert pedir('Aplique a organização em Downloads') == 'organizacao_sem_previa'
    assert pedir('Organize Downloads') == 'previa_organizacao'
    assert (pasta / 'notas.txt').exists()
    (pasta / 'notas.txt').write_text('notas alteradas', encoding='utf-8')
    assert pedir('Aplique a organização em Downloads') == 'previa_desatualizada'
    assert pedir('Organize Downloads') == 'previa_organizacao'
    assert pedir('Aplique a organização em Downloads') == 'organizado'
    assert (pasta / 'Textos' / 'notas.txt').read_text(encoding='utf-8') == 'notas alteradas'
    assert (pasta / 'livre.bin').exists()
    (pasta / 'foto.jpg').write_bytes(b'outra foto')
    assert pedir('Desfaça a organização em Downloads') == 'desfeito_parcial'
    assert (pasta / 'foto.jpg').read_bytes() == b'outra foto'
    assert (pasta / 'Imagens' / 'foto.jpg').read_bytes() == b'foto'
    assert (pasta / 'notas.txt').read_text(encoding='utf-8') == 'notas alteradas'


@pytest.mark.skipif(os.name != 'nt', reason='Executor Windows')
def test_lixeira_registra_identidade_e_recusa_restaurar_sobre_outro_arquivo(tmp_path, monkeypatch):
    from servicos.lixeira_pc import executar_lixeira

    arquivo = tmp_path / 'notas.txt'
    reciclagem = tmp_path / 'reciclado.txt'
    arquivo.write_text('original', encoding='utf-8')
    identidade = arquivo.stat().st_ino
    monkeypatch.setattr('servicos.lixeira_pc.enviar_para_lixeira', lambda caminho: caminho.rename(reciclagem))

    def restaurar(caminho, esperado):
        assert esperado[1] == identidade
        reciclagem.rename(caminho)
        return True

    monkeypatch.setattr('servicos.lixeira_pc._restaurar', restaurar)

    def pedir(texto):
        comando, parametro = interpretar_ordem_pc(texto)
        resultado = executar_lixeira(comando, tmp_path, 'Downloads', json.loads(parametro)['nome'], tmp_path / 'diario')
        assert validar_resultado_arquivo(comando, resultado)
        return resultado['arquivo']['estado']

    assert pedir('Envie notas.txt de Downloads para a lixeira') == 'na_lixeira'
    arquivo.write_text('outro', encoding='utf-8')
    assert pedir('Restaure notas.txt da lixeira em Downloads') == 'destino_existe'
    arquivo.rename(tmp_path / 'outro.txt')
    assert pedir('Restaure notas.txt da lixeira em Downloads') == 'restaurado'
    assert arquivo.read_text(encoding='utf-8') == 'original'


@pytest.mark.parametrize('verificada,estado', [(True, 'janela_confirmada'), (False, 'abertura_enviada')])
def test_abertura_distingue_arquivo_enviado_de_janela_verificada(tmp_path, verificada, estado):
    arquivo = tmp_path / 'teste.pdf'
    arquivo.touch()
    (tmp_path / 'teste.exe').touch()
    service = SimpleNamespace(abrir_documento_verificado=Mock(return_value=verificada))
    resultado = executar_arquivo('abrir_arquivo', {'pasta': 'Downloads', 'nome': 'teste'}, service, {'Downloads': tmp_path})
    assert resultado == {'arquivo': {'estado': estado, 'itens': ['Downloads/teste.pdf']}}
    service.abrir_documento_verificado.assert_called_once_with(arquivo)


def test_arquivo_ambiguo_e_caminho_fora_das_pastas_pessoais_nao_abrem(tmp_path):
    for nome in ('primeiro', 'segundo'):
        (tmp_path / nome).mkdir()
        (tmp_path / nome / 'teste.pdf').touch()
    service = SimpleNamespace(abrir_documento_verificado=Mock())
    pastas = {'Downloads': tmp_path}
    resultado = executar_arquivo('abrir_arquivo', {'pasta': 'Downloads', 'nome': 'teste.pdf'}, service, pastas)
    assert resultado['arquivo']['estado'] == 'ambiguo'
    assert resultado['arquivo']['itens'] == ['Downloads/primeiro/teste.pdf', 'Downloads/segundo/teste.pdf']
    for invalido in ('../teste.pdf', r'C:\Windows\teste.pdf', '/teste.pdf'):
        with pytest.raises(ValueError):
            executar_arquivo('abrir_arquivo', {'pasta': 'Downloads', 'nome': invalido}, service, pastas)
    service.abrir_documento_verificado.assert_not_called()


def test_resultado_arquivo_exige_contrato_e_rejeita_replay():
    confirmacoes = ConfirmacoesPC()
    assert confirmacoes.registrar('arquivo-1', 'abrir_arquivo')
    confirmacoes.atualizar('arquivo-1', 'concluido', {'primeiro_plano': True})
    assert confirmacoes.consultar('arquivo-1')['status'] == 'erro'
    valido = {'arquivo': {'estado': 'janela_confirmada', 'itens': ['Downloads/teste.pdf']}}
    assert validar_resultado_arquivo('abrir_arquivo', valido)
    assert confirmacoes.registrar('arquivo-2', 'abrir_arquivo')
    confirmacoes.atualizar('arquivo-2', 'concluido', valido)
    confirmacoes.atualizar('arquivo-2', 'erro')
    assert confirmacoes.consultar('arquivo-2')['resultado'] == valido
    assert confirmacoes.consultar('arquivo-2')['status'] == 'concluido'


def test_captura_grava_localmente_e_retorna_apenas_o_caminho_relativo(tmp_path):
    imagem = SimpleNamespace(save=lambda destino, format: destino.write(b'captura sintetica'))
    service = SimpleNamespace(capturar_tela=Mock(return_value=imagem))
    resultado = executar_arquivo('capturar_tela', '', service, {'Downloads': tmp_path})
    assert validar_resultado_arquivo('capturar_tela', resultado)
    assert resultado['arquivo']['estado'] == 'capturado'
    pasta, nome = resultado['arquivo']['itens'][0].split('/')
    assert pasta == 'Downloads'
    assert (tmp_path / nome).read_bytes() == b'captura sintetica'


def test_status_do_sistema_retorna_so_medicoes_validas():
    from servicos.comandos_pc import validar_status_pc

    sistema = {'cpu': 6, 'ram': 62.5, 'disco': 88}
    assert interpretar_ordem_pc('Como está o PC?') == ('system_status', '')
    assert validar_status_pc(executar('system_status', '', SimpleNamespace(status_sistema=lambda: sistema)))
    assert not validar_status_pc({'sistema': {**sistema, 'cpu': float('nan')}})


def test_janela_indicada_e_verificada_sem_focar_outra():
    sistema = SimpleNamespace(listar=Mock(return_value=[Janela(1, 'chrome.exe', 'Site'), Janela(2, 'notepad.exe', 'teste.txt')]),
                              estado=Mock(side_effect=[False, False, True]), agir=Mock())
    FocoJanelas(sistema, pausa=lambda _: None).controlar('janela_maximizar', 'notepad', Mock())
    sistema.agir.assert_called_once_with(2, 'janela_maximizar')


def test_documento_exige_janela_com_titulo_exato_ou_sufixo_de_aplicativo():
    antes = [Janela(1, 'chrome.exe', 'teste.pdf - Chrome')]
    sistema = SimpleNamespace(listar=Mock(return_value=antes + [Janela(2, 'msedge.exe', 'teste.pdf antigo - Edge')]))
    foco = FocoJanelas(sistema, pausa=lambda _: None)
    assert not foco.confirmar_documento({'teste.pdf', 'teste'}, antes, tentativas=1)
    sistema.listar.return_value = [Janela(1, 'chrome.exe', 'teste.pdf - Edge'), Janela(3, 'notepad.exe', ' teste.pdf - Bloco de notas')]
    assert foco.confirmar_documento({'teste.pdf', 'teste'}, antes, tentativas=1)


def test_reinicio_recusado_pelo_windows_sobe_erro(monkeypatch):
    run = Mock(side_effect=subprocess.CalledProcessError(1, ['shutdown.exe']))
    monkeypatch.setattr('servicos.pc_control_service.subprocess.run', run)
    with pytest.raises(subprocess.CalledProcessError):
        executar('reiniciar_pc', '', PcControlService())
    run.assert_called_once_with(['shutdown.exe', '/r', '/t', '60'], check=True)


def test_mouse_e_atalhos_do_relogio_passam_pelo_mesmo_executor():
    service = SimpleNamespace(mouse_move=Mock(), executar_macro=Mock())
    executar('mouse_move', '0,-12', service)
    executar('win_left', 'left', service)
    service.mouse_move.assert_called_once_with(0, -12)
    service.executar_macro.assert_called_once_with('win_left')
    with pytest.raises(ValueError):
        executar('mouse_move', '1,4000', service)

def test_leitura_sem_extensao_ou_pasta_e_ambiguidade(tmp_path):
    from servicos.arquivos_pc import executar_arquivo, validar_resultado_arquivo
    pastas = {p: tmp_path / p for p in ('Downloads', 'Documentos')}
    for pasta in pastas.values():
        pasta.mkdir()
    (pastas['Downloads'] / 'Carta.txt').write_text('Texto da carta', encoding='utf-8')
    dados = {'nome': 'Carta', 'pasta': ''}
    resultado = executar_arquivo('ler_arquivo', dados, None, pastas)
    assert resultado['arquivo']['texto'] == 'Texto da carta'
    (pastas['Documentos'] / 'Carta.md').write_text('Outra carta', encoding='utf-8')
    resultado = executar_arquivo('ler_arquivo', dados, None, pastas)
    assert resultado['arquivo']['estado'] == 'ambiguo'
    assert validar_resultado_arquivo('ler_arquivo', resultado)
