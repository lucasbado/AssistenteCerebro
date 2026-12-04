"""Catálogo da casa e ordens simples; não conhece hardware, rede ou agentes."""
import json
import re
import unicodedata
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config/casa.json"
ACOES = {"ligar_luz": "ligar", "turn_on_light": "ligar", "desligar_luz": "desligar",
         "turn_off_light": "desligar", "toggle_luz": "alternar", "toggle_light": "alternar",
         "consultar_luz": "consultar"}


def normalizar(texto):
    return " ".join("".join(c for c in unicodedata.normalize("NFD", str(texto).lower())
                            if unicodedata.category(c) != "Mn").strip(" .!?,").split())


CORES = {
    'vermelho': [255, 0, 0], 'verde': [0, 255, 0], 'azul': [0, 0, 255],
    'amarelo': [255, 255, 0], 'roxo': [128, 0, 255], 'rosa': [255, 64, 160],
    'laranja': [255, 128, 0], 'branco': [255, 255, 255], 'ciano': [0, 255, 255],
}
_CORES_FALADAS = {**{cor: cor for cor in CORES}, 'vermelha': 'vermelho', 'amarela': 'amarelo',
                  'roxa': 'roxo', 'branca': 'branco', 'violeta': 'roxo'}
_COR = '|'.join(_CORES_FALADAS)


def validar_ajuste_luz(ajuste):
    if not isinstance(ajuste, dict) or not ajuste or set(ajuste) - {'brightness_pct', 'rgb_color'}:
        raise ValueError('Ajuste de luz inválido.')
    if 'brightness_pct' in ajuste and (type(ajuste['brightness_pct']) is not int or not 0 <= ajuste['brightness_pct'] <= 100):
        raise ValueError('O brilho precisa ficar entre 0% e 100%.')
    if 'rgb_color' in ajuste:
        rgb = ajuste['rgb_color']
        if not isinstance(rgb, list) or len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb):
            raise ValueError('Cor da luz inválida.')
    if ajuste.get('brightness_pct') == 0 and 'rgb_color' in ajuste:
        raise ValueError('Ajuste a cor separadamente do brilho em 0%, que apaga a luz.')


def ajuste_luz_confirmado(ajuste, resultado):
    if resultado.get('state') != ('off' if ajuste.get('brightness_pct') == 0 else 'on'):
        return False
    if ajuste.get('brightness_pct') == 0:
        return True
    if 'brightness_pct' in ajuste:
        brilho = resultado.get('brightness')
        if type(brilho) not in (int, float) or not 0 <= brilho <= 255 or abs(brilho * 100 / 255 - ajuste['brightness_pct']) > 2:
            return False
    if 'rgb_color' in ajuste:
        rgb = resultado.get('rgb_color')
        if not isinstance(rgb, list) or len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in rgb) or not max(rgb):
            return False
        esperado = ajuste['rgb_color']
        if not max(esperado) or any(abs(a / max(rgb) - b / max(esperado)) > .18 for a, b in zip(rgb, esperado)):
            return False
    return True


def interpretar_ajuste_luz(t, *, frase_curta=True):
    from servicos.linguagem_relogio import numeros_falados
    t = re.sub(r'\b(meia|metade) (?:do )?brilho\b', '50%', t)
    dezenas = dict(sessenta=60, setenta=70, oitenta=80, noventa=90, cem=100)
    t = re.sub(r'\b(sessenta|setenta|oitenta|noventa|cem)(?: e (um|dois|tres|quatro|cinco|seis|sete|oito|nove))?(?= por cento|\s*%)',
               lambda m: str(dezenas[m[1]] + (int(numeros_falados(m[2])) if m[2] else 0)), t)
    ordem = re.fullmatch(r'(?:deix[ae]|coloqu[ea]|bota|bot[ea]|ponha|ajust[ea]|mud[ea]|troc[ae]|defin[ae]|lig[au]e?|acend[ae]|aument[ea]|baix[ea]|abaix[ea]|diminui[r]?|diminua|reduza|escureca) (.+)', numeros_falados(t))
    if ordem:
        corpo = ordem[1]
    elif frase_curta and re.fullmatch(rf'(?:a )?(?:luz|lampada|iluminacao)(?: .+)? (?:{_COR})', t):
        corpo = t
    else:
        return None
    alvo_valor = re.fullmatch(rf'(?:a )?(.+?) ((?:{_COR})(?: e .+| com .+)?)', corpo)
    if not alvo_valor:
        alvo_valor = re.fullmatch(r'(?:a |o )?(?:(?:cor|brilho|intensidade|luminosidade) (?:da|do|de) )?(.+?) (?:pra|para|em|a|na cor|de) (.+)', corpo)
    if not alvo_valor:
        return None
    alvo, valores = alvo_valor.groups()
    alvo = re.sub(r'^(?:a |o )?(?:(?:cor|brilho|intensidade|luminosidade) (?:da|do|de) )?', '', alvo)
    alvo = re.sub(r' (?:pra|para|em|na cor|de)$', '', alvo)
    alvo = re.sub(r' mais (?:fraca|fraco|baixa|baixo|forte|clara|escura)$', '', alvo)
    if not re.search(r'\b(?:luz|lampada|luzes|lampadas|iluminacao)\b', alvo):
        return None
    if re.search(r'\b(?:e|mas|depois|se|quando|nao|celular)\b', alvo):
        return None
    brilho = r'(?:(?:brilho|intensidade) (?:de|em) )?(?P<brilho>\d{1,3})\s*(?:%|por cento)(?: de brilho)?'
    cor = rf'(?:(?:a )?cor )?(?P<cor>{_COR})'
    ajuste = {}
    partes = re.split(r'\s+(?:e|com)\s+(?:em |a )?', valores)
    if not 1 <= len(partes) <= 2:
        return None
    for parte in partes:
        if (m := re.fullmatch(brilho, parte)) and 'brightness_pct' not in ajuste:
            ajuste['brightness_pct'] = int(m['brilho'])
        elif (m := re.fullmatch(cor, parte)) and 'rgb_color' not in ajuste:
            ajuste['rgb_color'] = CORES[_CORES_FALADAS[m['cor']]]
        else:
            return None
    return {'acao': 'ajustar', 'alvo': alvo.replace('do meu ', 'do ').replace('da minha ', 'da '), 'ajuste': ajuste}


class ControleCasa:
    def __init__(self, path=CONFIG_PATH):
        self.path = Path(path)

    def catalogo(self):
        dados = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(dados, dict):
            raise ValueError("Catálogo da casa inválido")
        for chave, item in dados.items():
            if not re.fullmatch(r"[a-z0-9_-]+", chave) or not isinstance(item, dict):
                raise ValueError("Dispositivo inválido no catálogo")
            if not re.fullmatch(r"light\.[a-z0-9_]+", item.get("entity_id", "")):
                raise ValueError("Luz sem entidade válida no catálogo")
        return dados

    def resolver(self, alvo):
        nome = normalizar(alvo)
        candidatos = []
        for chave, item in self.catalogo().items():
            nomes = [chave, item.get("nome", ""), item["entity_id"], *item.get("apelidos", [])]
            if nome in {normalizar(n) for n in nomes}:
                candidatos.append({"id": chave, **item})
        if len(candidatos) != 1:
            raise LookupError("Não identifiquei uma única luz cadastrada com esse nome. Diga qual luz você quer controlar.")
        return candidatos[0]

    def interpretar(self, texto):
        t = normalizar(texto)
        t = re.sub(r"^(?:(?:ei|e ai)[, ]+)?(?:ollie|olly|oli|olha)[, ]+", "", t)
        t = re.sub(r"^por favor[, ]+", "", t)
        t = re.sub(r"^(?:voce\s+)?(?:pode|poderia|consegue)\s+", "", t)
        t = re.sub(r"^(?:eu\s+)?quero que (?:voce\s+)?", "", t)
        t = re.sub(r"[, ]+(?:por favor|pra mim|para mim)$", "", t)
        if ajuste := interpretar_ajuste_luz(t, frase_curta=not str(texto).rstrip().endswith("?")):
            return ajuste
        consulta = re.fullmatch(r"(?:como (?:esta|estao)|qual (?:e )?o estado (?:da|das)|(?:a|as))\s+(.+?)(?:\s+(?:esta|estao)\s+(?:acesa|acesas|apagada|apagadas|ligada|ligadas|desligada|desligadas))?", t)
        ordem = re.fullmatch(r"(desliga[r]?|desligue|apaga[r]?|apague|liga[r]?|ligue|acende[r]?|acenda|alterna[r]?|alterne)\s+(.+)", t)
        if not ordem and not consulta:
            return None
        alvo = ordem.group(2) if ordem else consulta.group(1)
        alvo = re.sub(r"^(?:a|as|minha|minhas)\s+", "", alvo)
        alvo = alvo.replace("do meu ", "do ").replace("da minha ", "da ")
        # O parser só captura luzes; ordens de PC e outros pedidos seguem seu fluxo.
        if not re.search(r"\b(?:luz|luzes|lampada|lampadas|luzinha|iluminacao)\b", alvo):
            return None
        if re.search(r"\b(?:e|mas|depois|se|quando|nao)\b", alvo):
            return None
        acao = "consultar"
        if ordem:
            verbo = ordem.group(1)
            acao = "desligar" if verbo.startswith(("deslig", "apag")) else "ligar" if verbo.startswith(("lig", "acend")) else "alternar"
        return {"acao": acao, "alvo": alvo}


controle_casa = ControleCasa()
