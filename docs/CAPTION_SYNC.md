# Agente de Sincronia de Legendas + Título/CTA animados

## Agente de Sincronia (`backend/app/caption_sync.py`)
Enquadra a legenda com o áudio: em vez de estimar o tempo de cada
palavra proporcionalmente, ouve a narração gerada e usa os tempos reais.

1. **Whisper local** (faster-whisper, modelo `base`, CPU int8,
   `word_timestamps=True`) sobre o áudio final da produção.
2. **Alinhamento roteiro ↔ voz**: casamento por sequência
   (SequenceMatcher sobre palavras normalizadas sem acento/pontuação).
   O texto exibido é sempre o do roteiro — se o Whisper ouvir "seagull"
   onde o roteiro diz "secret", a legenda mostra "secret" no tempo da
   palavra ouvida. Palavra comida/inserida tem o tempo interpolado
   entre os vizinhos casados; tempos sempre monotônicos.
3. **Fallback honesto**: Whisper indisponível, sem voz reconhecível ou
   menos de 45% das palavras casadas → estimativa proporcional
   (`subtitles.word_timings`), com o método e o motivo registrados no
   diário da produção ("Agente de Sincronia").
4. **Padrão no modo sem GPU** (e na montagem em geral, pois roda sobre
   o áudio final): desligar com `BEYOND_CAPTION_SYNC=0`;
   modelo com `BEYOND_WHISPER_MODEL=tiny|base|small`.

Vale para todos os presets (karaokê acende na palavra certa, pop/bold
entram no grupo certo, máquina de escrever digita no ritmo da voz).

Limites: Whisper `base` pode errar palavra rara/nome próprio (o
alinhamento corrige o texto pelo roteiro, mas o tempo é o da palavra
ouvida); música alta sob a voz pode reduzir o casamento — o ducking da
Orquestra ajuda; sincronia é por palavra, não por sílaba.

## Fontes (`assets/fonts/`, todas livres, origem registrada)
Display: Anton, Archivo Black, Russo One, Bangers · Condensada:
Bebas Neue, Oswald · Serifada: Cinzel, Playfair Display, Lora ·
Moderna: Montserrat, Poppins, Space Grotesk · Script: Pacifico ·
Sistema: Noto Sans, DejaVu Sans. Licenças OFL 1.1 (DejaVu: livre
Bitstream Vera), fonte Google Fonts — catálogo em
`GET /api/subtitle-presets` com categoria, arquivo e licença por fonte.

## Animações de título de abertura e CTA final
Presets combináveis com qualquer preset de legenda e fonte
(`title_animation`/`cta_animation`/`title_font`/`cta_font` no estilo;
padrão: título `fade_zoom` em Cinzel, CTA `pop_elastico` em Anton):

| Preset | Efeito (ASS/libass) |
|---|---|
| `fade_zoom` | surge suave crescendo |
| `slide_up` | sobe de baixo com fade |
| `pop_elastico` | estoura maior e assenta elástico |
| `maquina_escrever` | letra a letra com cursor |
| `brilho_varredura` | brilho dourado varre palavra a palavra |
| `letras_caindo` | cada letra cai no lugar |
| `sublinhado` | linha cresce embaixo do texto |

Título longo/fonte larga tem auto-ajuste de tamanho para não vazar da
tela. Textos na tela livres também aceitam `animation` e `font` por item.
Sem preview fingido: a conferência é no vídeo renderizado (frames).
