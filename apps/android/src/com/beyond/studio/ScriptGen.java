package com.beyond.studio;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Roteiro local simples por templates (sem IA nesta versão).
 * Transforma a ideia em cenas com narração pt-BR e termos de busca de imagem.
 */
public class ScriptGen {

    private static final Set<String> STOP = new HashSet<String>(Arrays.asList(
            "de", "da", "do", "das", "dos", "a", "o", "as", "os", "e", "em", "no", "na",
            "nos", "nas", "um", "uma", "que", "para", "por", "com", "sem", "sobre",
            "como", "mais", "muito", "seu", "sua", "ao", "à", "é", "foi", "ser"));

    public static List<Scene> generate(String idea, int targetSec) {
        String tema = idea == null ? "" : idea.trim();
        if (tema.isEmpty()) tema = "os mistérios do universo";
        String temaCap = tema.substring(0, 1).toUpperCase() + tema.substring(1);
        String keywords = keywords(tema);

        int sceneCount = targetSec <= 15 ? 4 : (targetSec <= 30 ? 6 : 10);

        List<String> lines = new ArrayList<String>();
        lines.add("Você já parou para pensar em " + tema + "? Prepare-se, porque o que vem a seguir vai te surpreender.");
        lines.add("Tudo começa com um detalhe que quase ninguém percebe quando o assunto é " + tema + ".");
        lines.add("Olhando de perto, " + tema + " revela padrões que desafiam o que a gente imaginava.");
        lines.add("E não para por aí: cada nova descoberta sobre " + tema + " levanta perguntas ainda maiores.");
        lines.add("Especialistas afirmam que entender " + tema + " pode mudar a forma como vemos o mundo.");
        lines.add("Mas o mais impressionante ainda está por vir, e quase ninguém fala sobre isso.");
        lines.add("Quando juntamos todas as peças, " + tema + " conta uma história muito maior do que parece.");
        lines.add("É por isso que tanta gente está fascinada: " + tema + " mistura mistério, ciência e imaginação.");
        lines.add("E a pergunta que fica é: o que mais ainda não sabemos sobre " + tema + "?");
        lines.add("Se você curtiu essa viagem por " + tema + ", siga o canal para a parte dois. Até a próxima!");

        String[] modifiers = {
                "cinematic wide shot", "close up detail", "dramatic light",
                "aerial view", "night sky", "abstract texture",
                "landscape", "stars galaxy", "mysterious atmosphere", "sunrise horizon"
        };

        List<Scene> scenes = new ArrayList<Scene>();
        for (int i = 0; i < sceneCount; i++) {
            int idx = sceneCount == 1 ? 0
                    : (int) Math.round(i * (lines.size() - 1) / (double) (sceneCount - 1));
            String query = (keywords + " " + modifiers[i % modifiers.length]).trim();
            Scene s = new Scene(lines.get(idx), query);
            s.isFirst = i == 0;
            s.isLast = i == sceneCount - 1;
            scenes.add(s);
        }
        return scenes;
    }

    public static String titleFor(String idea) {
        String t = idea == null ? "" : idea.trim();
        if (t.isEmpty()) t = "Os mistérios do universo";
        if (t.length() > 48) t = t.substring(0, 48).trim() + "…";
        return t.substring(0, 1).toUpperCase() + t.substring(1);
    }

    private static String keywords(String tema) {
        StringBuilder sb = new StringBuilder();
        int count = 0;
        for (String w : tema.toLowerCase().replaceAll("[^\\p{L}\\p{N} ]", " ").split("\\s+")) {
            if (w.length() < 3 || STOP.contains(w)) continue;
            if (sb.length() > 0) sb.append(' ');
            sb.append(w);
            if (++count >= 4) break;
        }
        return sb.length() == 0 ? tema : sb.toString();
    }
}
