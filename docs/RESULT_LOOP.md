# Loop de resultado cauteloso — só leitura, sugestão, ok do Teilon

Processo definido em 14 dez 2026 para aprender com o desempenho dos
vídeos publicados (Beyond Curious e demais canais) **sem tocar em
nada** sem autorização. Vale para vídeo narrado, que é o foco do
estúdio; nada aqui publica, edita ou agenda por conta própria.

## Regra central

> **Nunca alterar título, thumbnail, descrição, tags, tela final ou
> publicação — nem publicar vídeo novo, Short de corte ou comentário —
> sem o ok explícito do Teilon para aquela ação.**
>
> O loop observa, compara e **sugere**. Quem decide e autoriza é ele,
> ação por ação. Silêncio não é ok; ok para um vídeo não vale para o
> próximo.

## O ciclo

1. **Base na publicação**: ao publicar (sempre com ok dele), registrar
   título, URL, data/hora e a primeira checagem de métricas assim que
   houver número — essa é a **base** de comparação daquele vídeo.
2. **Checagens agendadas, somente leitura**: em horários combinados
   com ele (ex.: manhã seguinte à publicação, depois 3 e 7 dias),
   ler visualizações, likes, comentários e inscritos ganhos, e
   acrescentar uma nova checagem ao registro. Checagem é leitura:
   não clica em editar, não responde comentário, não fixa nada.
   - Acesso a métrica de plataforma só pelo caminho já autorizado
     por ele. **Sem autorização nova, nenhum acesso novo** — em
     especial, nada de entrar no YouTube/Studio por este processo.
     Sem acesso autorizado, as métricas entram manualmente no JSON
     local (ele passa os números ou um print, e o registro é feito
     a partir disso, declarado como manual).
3. **Comparação com a base**: cada relatório compara a última
   checagem com a anterior **e** com a base, com ritmo
   (visualizações/dia) entre checagens. Número solto, sem base e sem
   período, não vira conclusão ("foi bem/mal") — canal pequeno tem
   variância alta, e um vídeo só não prova padrão.
4. **Sugestões ao Teilon**: o relatório termina em sugestões curtas e
   concretas (ex.: "ritmo forte: Short de corte deste tema?",
   "comentários pedindo parte 2: pauta do próximo?", "ritmo zerado:
   revisar gancho/título do próximo, não deste"). Cada sugestão diz o
   que seria feito e espera o ok dele antes de qualquer execução.
5. **Registro do que foi decidido**: ok, não ou "depois" ficam
   anotados junto do vídeo, para o próximo relatório não repetir
   sugestão já recusada nem fingir que algo foi feito.

## Ferramenta local: scripts/result_report.py

Relatório a partir de JSON local de métricas — **sem rede, sem login,
sem acessar plataforma nenhuma**. Só lê o arquivo e imprime a
comparação (base × anterior × última, ritmo/dia) e as sugestões.

```bash
python3 scripts/result_report.py data/result-metrics.json
python3 scripts/result_report.py data/result-metrics.json --output relatorio.md
```

Formato do `data/result-metrics.json` (pasta `data/` é local, fora do
git; preencher manualmente ou a partir de exportação autorizada):

```json
{
  "videos": [
    {
      "title": "Tomorrow Night the Sky Explodes",
      "url": "https://youtu.be/UL7fy-zu1xs",
      "published_at": "2026-12-12",
      "snapshots": [
        {"checked_at": "2026-12-13T09:33:00-03:00", "views": 0,
         "likes": 0, "comments": 0},
        {"checked_at": "2026-12-14T09:33:00-03:00", "views": 0,
         "likes": 0, "comments": 0}
      ]
    }
  ]
}
```

(Exemplo de formato com números zerados — não são métricas reais;
preencher com a leitura de verdade na hora da checagem.)

- `snapshots` em ordem de tempo; a primeira é a base.
- `likes`, `comments` e `subscribers_gained` são opcionais por
  checagem; campo ausente aparece como "—", nunca como zero inventado.
- Com uma checagem só, o relatório diz "só há a base" e não conclui.
- Testes: `tests/test_result_report.py`, incluindo a garantia de que
  o script não importa biblioteca de rede.

## Limites honestos

- Métrica manual pode atrasar ou vir incompleta; o relatório declara
  a data de cada checagem para isso ficar visível.
- Sugestão automática do script é heurística simples (ritmo e
  comentários), não estratégia: a leitura de pauta continua sendo
  conversa com o Teilon, plataforma por plataforma.
- Agendar as checagens (cron/lembrete) é passo separado, com o ok
  dele sobre horário e frequência — este documento não agenda nada.
