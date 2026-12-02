import json

import pytest

from servicos.video_youtube import executar, url_canonica


def test_resumo_aceita_somente_video_publico_canonico():
    assert url_canonica('https://youtu.be/9hE5-98ZeCg') == 'https://www.youtube.com/watch?v=9hE5-98ZeCg'
    resultado = executar(json.dumps({'url': 'https://www.youtube.com/watch?v=9hE5-98ZeCg&t=12'}),
                        gerar=lambda url: 'Demonstração resumida.' if url.endswith('9hE5-98ZeCg') else '')
    assert 'Demonstração resumida' in resultado['resposta']


@pytest.mark.parametrize('url', [
    'http://www.youtube.com/watch?v=9hE5-98ZeCg',
    'https://youtube.com.evil.test/watch?v=9hE5-98ZeCg',
    'https://www.youtube.com/redirect?url=https://evil.test',
    'https://www.youtube.com/watch?v=curto',
])
def test_resumo_rejeita_links_fora_do_video(url):
    with pytest.raises(ValueError):
        url_canonica(url)
