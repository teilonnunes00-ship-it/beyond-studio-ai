package com.beyond.studio;

import android.graphics.Bitmap;
import java.io.File;

/** Uma cena do vídeo: narração, busca de imagem e áudio sintetizado. */
public class Scene {
    public String narration;
    public String imageQuery;
    public Bitmap image;          // pode ser null (fundo gerado)
    public String imageCredit;    // fonte da imagem, quando houver
    public File audioFile;        // WAV do TTS (ou silêncio)
    public double durationSec;    // duração real do áudio
    public boolean isFirst;
    public boolean isLast;

    public Scene(String narration, String imageQuery) {
        this.narration = narration;
        this.imageQuery = imageQuery;
    }
}
