package com.beyond.studio;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLExt;
import android.opengl.EGLSurface;
import android.opengl.GLES20;
import android.opengl.GLUtils;
import android.view.Surface;

import java.io.File;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;
import java.util.ArrayList;
import java.util.List;

/**
 * Renderiza o MP4 100% no aparelho: frames compostos com Canvas (imagem com
 * Ken Burns + legenda animada + título/CTA), codificados em H.264 via
 * MediaCodec (surface de entrada EGL) + AAC, muxados com MediaMuxer.
 */
public class VideoRenderer {

    public static final int STYLE_KARAOKE = 0;
    public static final int STYLE_BOLD = 1;
    public static final int STYLE_CINEMATIC = 2;

    private static final int FPS = 24;
    private static final int AUDIO_RATE = 44100;

    public interface Progress {
        /** pct 0..100 da etapa de renderização. */
        void onProgress(int pct, String stage);
        boolean isCancelled();
    }

    private final Context ctx;
    private final int width;
    private final int height;
    private final int style;
    private final String title;

    private Typeface fontAnton;
    private Typeface fontMontserrat;
    private Typeface fontPlayfair;

    public VideoRenderer(Context ctx, int width, int height, int style, String title) {
        this.ctx = ctx;
        this.width = width;
        this.height = height;
        this.style = style;
        this.title = title;
        fontAnton = loadFont("fonts/Anton-Regular.ttf", Typeface.DEFAULT_BOLD);
        fontMontserrat = loadFont("fonts/Montserrat.ttf", Typeface.DEFAULT_BOLD);
        fontPlayfair = loadFont("fonts/PlayfairDisplay.ttf", Typeface.SERIF);
    }

    private Typeface loadFont(String asset, Typeface fallback) {
        try {
            return Typeface.createFromAsset(ctx.getAssets(), asset);
        } catch (Exception e) {
            return fallback;
        }
    }

    // ------------------------------------------------------------------ mux
    private static class Pending {
        ByteBuffer data;
        MediaCodec.BufferInfo info;
    }

    private MediaMuxer muxer;
    private int videoTrack = -1;
    private int audioTrack = -1;
    private boolean muxerStarted = false;
    private final List<Pending> pendingVideo = new ArrayList<Pending>();
    private final List<Pending> pendingAudio = new ArrayList<Pending>();

    private void maybeStartMuxer() {
        if (!muxerStarted && videoTrack >= 0 && audioTrack >= 0) {
            muxer.start();
            muxerStarted = true;
            flushPending(pendingVideo, videoTrack);
            flushPending(pendingAudio, audioTrack);
        }
    }

    private void flushPending(List<Pending> list, int track) {
        for (Pending p : list) muxer.writeSampleData(track, p.data, p.info);
        list.clear();
    }

    private void writeSample(boolean isVideo, ByteBuffer buf, MediaCodec.BufferInfo info) {
        if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) return;
        if (info.size <= 0) return;
        buf.position(info.offset);
        buf.limit(info.offset + info.size);
        if (muxerStarted) {
            muxer.writeSampleData(isVideo ? videoTrack : audioTrack, buf, info);
        } else {
            Pending p = new Pending();
            p.data = ByteBuffer.allocateDirect(info.size);
            p.data.put(buf);
            p.data.flip();
            p.info = new MediaCodec.BufferInfo();
            p.info.set(0, info.size, info.presentationTimeUs, info.flags);
            (isVideo ? pendingVideo : pendingAudio).add(p);
        }
    }

    /** Drena saídas de um codec. Retorna true se chegou o EOS. */
    private boolean drain(MediaCodec codec, boolean isVideo, long timeoutUs) {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (true) {
            int idx = codec.dequeueOutputBuffer(info, timeoutUs);
            if (idx == MediaCodec.INFO_TRY_AGAIN_LATER) return false;
            if (idx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat fmt = codec.getOutputFormat();
                if (isVideo) videoTrack = muxer.addTrack(fmt);
                else audioTrack = muxer.addTrack(fmt);
                maybeStartMuxer();
                continue;
            }
            if (idx < 0) continue;
            ByteBuffer buf = codec.getOutputBuffer(idx);
            if (buf != null) writeSample(isVideo, buf, info);
            boolean eos = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
            codec.releaseOutputBuffer(idx, false);
            if (eos) return true;
            timeoutUs = 0;
        }
    }

    // ---------------------------------------------------------------- audio
    private short[] buildPcm(List<Scene> scenes, double totalSec) {
        int totalSamples = (int) (totalSec * AUDIO_RATE);
        short[] pcm = new short[totalSamples];
        int pos = 0;
        for (Scene s : scenes) {
            int sceneSamples = (int) (s.durationSec * AUDIO_RATE);
            try {
                if (s.audioFile != null && s.audioFile.exists()) {
                    short[] mono = WavUtil.toMono44100(WavUtil.read(s.audioFile));
                    int n = Math.min(mono.length, Math.min(sceneSamples, totalSamples - pos));
                    if (n > 0) System.arraycopy(mono, 0, pcm, pos, n);
                }
            } catch (Exception ignored) {
                // silêncio nesta cena
            }
            pos += sceneSamples;
            if (pos >= totalSamples) break;
        }
        return pcm;
    }

    // ---------------------------------------------------------------- render
    public void render(List<Scene> scenes, File outFile, Progress progress) throws Exception {
        double totalSec = 0;
        for (Scene s : scenes) totalSec += Math.max(1.0, s.durationSec);
        int totalFrames = Math.max(1, (int) Math.round(totalSec * FPS));
        short[] pcm = buildPcm(scenes, totalSec);

        MediaCodec videoCodec = null;
        MediaCodec audioCodec = null;
        EglCore egl = null;
        boolean success = false;
        try {
            MediaFormat vFmt = MediaFormat.createVideoFormat(
                    MediaFormat.MIMETYPE_VIDEO_AVC, width, height);
            vFmt.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            vFmt.setInteger(MediaFormat.KEY_BIT_RATE, 4_000_000);
            vFmt.setInteger(MediaFormat.KEY_FRAME_RATE, FPS);
            vFmt.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2);
            videoCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
            videoCodec.configure(vFmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            Surface inputSurface = videoCodec.createInputSurface();
            videoCodec.start();

            MediaFormat aFmt = MediaFormat.createAudioFormat(
                    MediaFormat.MIMETYPE_AUDIO_AAC, AUDIO_RATE, 1);
            aFmt.setInteger(MediaFormat.KEY_AAC_PROFILE,
                    MediaCodecInfo.CodecProfileLevel.AACObjectLC);
            aFmt.setInteger(MediaFormat.KEY_BIT_RATE, 96_000);
            aFmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16_384);
            audioCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC);
            audioCodec.configure(aFmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            audioCodec.start();

            if (outFile.exists()) outFile.delete();
            muxer = new MediaMuxer(outFile.getAbsolutePath(),
                    MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);

            egl = new EglCore(inputSurface);
            Bitmap frame = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
            Canvas canvas = new Canvas(frame);

            int audioPos = 0;              // amostras já enfileiradas
            boolean audioEosQueued = false;
            boolean audioDone = false;
            boolean videoDone = false;

            // limites de tempo de cada cena
            double[] sceneStart = new double[scenes.size()];
            double acc = 0;
            for (int i = 0; i < scenes.size(); i++) {
                sceneStart[i] = acc;
                acc += Math.max(1.0, scenes.get(i).durationSec);
            }

            for (int f = 0; f < totalFrames; f++) {
                if (progress.isCancelled()) throw new InterruptedException("cancelado");
                double t = f / (double) FPS;
                int si = sceneIndexAt(sceneStart, scenes, t);
                Scene scene = scenes.get(si);
                double sceneT = t - sceneStart[si];
                double sceneDur = Math.max(1.0, scene.durationSec);

                drawFrame(canvas, scene, si, sceneT, sceneDur);
                egl.drawFrame(frame, (long) (t * 1_000_000_000L));

                // alimenta áudio um pouco à frente do vídeo
                long framePtsUs = (long) (t * 1_000_000L);
                while (!audioEosQueued
                        && (audioPos * 1_000_000L / AUDIO_RATE) < framePtsUs + 500_000L) {
                    int fed = feedAudio(audioCodec, pcm, audioPos);
                    if (fed < 0) break; // sem buffer livre agora
                    if (fed == 0) { audioEosQueued = true; break; }
                    audioPos += fed;
                }
                if (!audioDone) audioDone = drain(audioCodec, false, 0);
                videoDone = drain(videoCodec, true, 0);

                if (f % 6 == 0 || f == totalFrames - 1) {
                    int pct = (int) ((f + 1) * 100L / totalFrames);
                    progress.onProgress(pct,
                            "Renderizando cena " + (si + 1) + "/" + scenes.size());
                }
            }

            videoCodec.signalEndOfInputStream();
            long deadline = System.currentTimeMillis() + 60_000;
            while ((!videoDone || !audioDone) && System.currentTimeMillis() < deadline) {
                if (progress.isCancelled()) throw new InterruptedException("cancelado");
                if (!audioEosQueued) {
                    int fed = feedAudio(audioCodec, pcm, audioPos);
                    if (fed == 0) audioEosQueued = true;
                    else if (fed > 0) audioPos += fed;
                }
                if (!audioDone) audioDone = drain(audioCodec, false, 10_000);
                if (!videoDone) videoDone = drain(videoCodec, true, 10_000);
            }
            if (!videoDone || !audioDone)
                throw new Exception("Tempo esgotado finalizando o vídeo");

            progress.onProgress(100, "Finalizando");
            success = true;
        } finally {
            if (egl != null) egl.release();
            if (videoCodec != null) {
                try { videoCodec.stop(); } catch (Exception ignored) {}
                videoCodec.release();
            }
            if (audioCodec != null) {
                try { audioCodec.stop(); } catch (Exception ignored) {}
                audioCodec.release();
            }
            if (muxer != null) {
                if (muxerStarted && success) {
                    try { muxer.stop(); } catch (Exception ignored) {}
                }
                muxer.release();
                muxer = null;
            }
        }
    }

    /** Enfileira um pedaço de PCM. Retorna amostras enfileiradas, 0=EOS, -1=ocupado. */
    private int feedAudio(MediaCodec codec, short[] pcm, int pos) {
        int idx = codec.dequeueInputBuffer(0);
        if (idx < 0) return -1;
        ByteBuffer buf = codec.getInputBuffer(idx);
        if (pos >= pcm.length) {
            codec.queueInputBuffer(idx, 0, 0,
                    pcm.length * 1_000_000L / AUDIO_RATE,
                    MediaCodec.BUFFER_FLAG_END_OF_STREAM);
            return 0;
        }
        int maxSamples = buf.capacity() / 2;
        int n = Math.min(maxSamples, pcm.length - pos);
        buf.clear();
        for (int i = 0; i < n; i++) {
            buf.put((byte) (pcm[pos + i] & 0xFF));
            buf.put((byte) ((pcm[pos + i] >> 8) & 0xFF));
        }
        long ptsUs = pos * 1_000_000L / AUDIO_RATE;
        codec.queueInputBuffer(idx, 0, n * 2, ptsUs, 0);
        return n;
    }

    private int sceneIndexAt(double[] starts, List<Scene> scenes, double t) {
        int idx = 0;
        for (int i = 0; i < scenes.size(); i++) {
            if (t >= starts[i]) idx = i;
        }
        return idx;
    }

    // ------------------------------------------------------------- desenho
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);

    private void drawFrame(Canvas canvas, Scene scene, int sceneIdx,
                           double sceneT, double sceneDur) {
        double p = Math.min(1.0, sceneT / sceneDur);
        // fundo
        if (scene.image != null && !scene.image.isRecycled()) {
            boolean zoomIn = sceneIdx % 2 == 0;
            double scale = zoomIn ? 1.0 + 0.10 * p : 1.10 - 0.10 * p;
            float dw = (float) (width * scale);
            float dh = (float) (height * scale);
            float panX = (float) ((p - 0.5) * width * 0.03) * (zoomIn ? 1 : -1);
            float left = (width - dw) / 2f + panX;
            float top = (height - dh) / 2f;
            paint.setAlpha(255);
            canvas.drawBitmap(scene.image, null,
                    new RectF(left, top, left + dw, top + dh), paint);
        } else {
            drawGeneratedBackground(canvas, sceneIdx, p);
        }
        // sombra inferior para legibilidade
        paint.setShader(new LinearGradient(0, height * 0.45f, 0, height,
                Color.TRANSPARENT, Color.argb(190, 0, 0, 0), Shader.TileMode.CLAMP));
        canvas.drawRect(0, height * 0.45f, width, height, paint);
        paint.setShader(null);

        if (scene.isFirst) drawTitle(canvas, sceneT, sceneDur);
        if (scene.isLast) drawCta(canvas);
        drawSubtitle(canvas, scene, p, sceneT);
        if (scene.imageCredit != null) {
            textPaint.setTypeface(fontMontserrat);
            textPaint.setTextSize(width * 0.022f);
            textPaint.setColor(Color.argb(170, 255, 255, 255));
            textPaint.setTextAlign(Paint.Align.RIGHT);
            textPaint.setStyle(Paint.Style.FILL);
            canvas.drawText("Imagem: " + scene.imageCredit,
                    width * 0.97f, height * 0.985f, textPaint);
        }
    }

    private void drawGeneratedBackground(Canvas canvas, int idx, double p) {
        int[][] palettes = {
                {0xFF1A1B4B, 0xFF6D28D9}, {0xFF082F49, 0xFF0EA5E9},
                {0xFF3B0764, 0xFFDB2777}, {0xFF052E16, 0xFF16A34A},
                {0xFF431407, 0xFFF59E0B}, {0xFF111827, 0xFF6366F1}
        };
        int[] pal = palettes[idx % palettes.length];
        paint.setShader(new LinearGradient(0, 0, width, height,
                pal[0], pal[1], Shader.TileMode.CLAMP));
        canvas.drawRect(0, 0, width, height, paint);
        paint.setShader(null);
        paint.setColor(Color.argb(50, 255, 255, 255));
        for (int i = 0; i < 5; i++) {
            float cx = width * (0.15f + 0.18f * i);
            float cy = (float) (height * (0.25 + 0.12 * i) - p * height * 0.05);
            canvas.drawCircle(cx, cy, width * (0.10f + 0.03f * i), paint);
        }
        paint.setAlpha(255);
    }

    private void drawTitle(Canvas canvas, double sceneT, double sceneDur) {
        int alpha = 255;
        if (sceneT < 0.5) alpha = (int) (255 * sceneT / 0.5);
        else if (sceneDur - sceneT < 0.5)
            alpha = (int) (255 * Math.max(0, sceneDur - sceneT) / 0.5);
        textPaint.setTypeface(fontAnton);
        textPaint.setTextSize(width * 0.068f);
        textPaint.setTextAlign(Paint.Align.CENTER);
        List<String> lines = wrapText(title.toUpperCase(), textPaint, width * 0.86f, 3);
        float lineH = width * 0.068f * 1.15f;
        float blockH = lineH * lines.size() + width * 0.05f;
        float top = height * 0.06f;
        paint.setColor(Color.argb((int) (alpha * 0.55f), 0, 0, 0));
        canvas.drawRoundRect(new RectF(width * 0.05f, top, width * 0.95f, top + blockH),
                width * 0.03f, width * 0.03f, paint);
        textPaint.setStyle(Paint.Style.FILL);
        textPaint.setColor(Color.argb(alpha, 255, 255, 255));
        float y = top + width * 0.025f + width * 0.068f;
        for (String line : lines) {
            canvas.drawText(line, width / 2f, y, textPaint);
            y += lineH;
        }
    }

    private void drawCta(Canvas canvas) {
        String cta = "SIGA PARA A PARTE 2!";
        textPaint.setTypeface(fontAnton);
        textPaint.setTextSize(width * 0.052f);
        textPaint.setTextAlign(Paint.Align.CENTER);
        float tw = textPaint.measureText(cta);
        float cx = width / 2f;
        float cy = height * 0.14f;
        paint.setColor(Color.argb(230, 255, 193, 7));
        canvas.drawRoundRect(new RectF(cx - tw / 2 - width * 0.04f, cy - width * 0.055f,
                        cx + tw / 2 + width * 0.04f, cy + width * 0.035f),
                width * 0.045f, width * 0.045f, paint);
        textPaint.setStyle(Paint.Style.FILL);
        textPaint.setColor(Color.rgb(20, 20, 20));
        canvas.drawText(cta, cx, cy + width * 0.018f, textPaint);
    }

    private void drawSubtitle(Canvas canvas, Scene scene, double p, double sceneT) {
        String text = scene.narration == null ? "" : scene.narration.trim();
        if (text.isEmpty()) return;
        String[] words = text.split("\\s+");
        int current = Math.min(words.length - 1, (int) (p * words.length));

        float textSize;
        float baseY; // centro vertical do bloco
        int normalColor = Color.WHITE;
        int highlightColor = Color.rgb(255, 213, 0);
        boolean uppercase = false;
        boolean box = false;
        int alpha = 255;

        switch (style) {
            case STYLE_BOLD:
                textPaint.setTypeface(fontAnton);
                textSize = width * 0.078f;
                baseY = height * 0.66f;
                uppercase = true;
                highlightColor = Color.rgb(255, 213, 0);
                break;
            case STYLE_CINEMATIC:
                textPaint.setTypeface(fontPlayfair);
                textSize = width * 0.046f;
                baseY = height * 0.86f;
                highlightColor = Color.rgb(255, 236, 179);
                if (sceneT < 0.4) alpha = (int) (255 * sceneT / 0.4);
                break;
            default: // karaokê
                textPaint.setTypeface(fontMontserrat);
                textPaint.setFakeBoldText(true);
                textSize = width * 0.054f;
                baseY = height * 0.80f;
                box = true;
                break;
        }
        textPaint.setTextSize(textSize);
        textPaint.setTextAlign(Paint.Align.LEFT);
        if (style == STYLE_CINEMATIC) textPaint.setLetterSpacing(0.04f);
        else textPaint.setLetterSpacing(0f);

        // no bold viral mostra só o bloco de 4 palavras ao redor da atual
        int from = 0, to = words.length;
        if (style == STYLE_BOLD) {
            from = (current / 4) * 4;
            to = Math.min(words.length, from + 4);
        }

        // quebra em linhas
        float maxW = width * 0.88f;
        float spaceW = textPaint.measureText(" ");
        List<List<Integer>> lines = new ArrayList<List<Integer>>();
        List<Integer> line = new ArrayList<Integer>();
        float lineW = 0;
        for (int i = from; i < to; i++) {
            String w = display(words[i], uppercase, style);
            float ww = textPaint.measureText(w);
            if (!line.isEmpty() && lineW + spaceW + ww > maxW) {
                lines.add(line);
                line = new ArrayList<Integer>();
                lineW = 0;
            }
            if (!line.isEmpty()) lineW += spaceW;
            line.add(i);
            lineW += ww;
        }
        if (!line.isEmpty()) lines.add(line);

        float lineH = textSize * 1.25f;
        float blockH = lineH * lines.size();
        float startY = baseY - blockH / 2f + textSize;

        if (box) {
            paint.setColor(Color.argb(120, 0, 0, 0));
            canvas.drawRoundRect(new RectF(width * 0.04f, startY - textSize * 1.15f,
                            width * 0.96f, startY - textSize + blockH + textSize * 0.35f),
                    width * 0.025f, width * 0.025f, paint);
        }

        float y = startY;
        for (List<Integer> ln : lines) {
            float total = 0;
            for (int i = 0; i < ln.size(); i++) {
                if (i > 0) total += spaceW;
                total += textPaint.measureText(display(words[ln.get(i)], uppercase, style));
            }
            float x = (width - total) / 2f;
            for (int idx : ln) {
                String w = display(words[idx], uppercase, style);
                boolean isCurrent = idx == current;
                boolean spoken = idx < current;
                int color = isCurrent ? highlightColor
                        : (style == STYLE_KARAOKE && !spoken
                                ? Color.argb(alpha, 210, 210, 210)
                                : Color.argb(alpha, 255, 255, 255));
                if (isCurrent) color = Color.argb(alpha,
                        Color.red(highlightColor), Color.green(highlightColor),
                        Color.blue(highlightColor));
                // contorno
                textPaint.setStyle(Paint.Style.STROKE);
                textPaint.setStrokeWidth(textSize * (style == STYLE_BOLD ? 0.16f : 0.10f));
                textPaint.setColor(Color.argb(alpha, 0, 0, 0));
                canvas.drawText(w, x, y, textPaint);
                // preenchimento
                textPaint.setStyle(Paint.Style.FILL);
                textPaint.setColor(color);
                canvas.drawText(w, x, y, textPaint);
                x += textPaint.measureText(w) + spaceW;
            }
            y += lineH;
        }
        textPaint.setFakeBoldText(false);
        textPaint.setLetterSpacing(0f);
    }

    private String display(String word, boolean uppercase, int style) {
        if (uppercase) return word.toUpperCase();
        if (style == STYLE_CINEMATIC) return word.toLowerCase();
        return word;
    }

    private List<String> wrapText(String text, Paint p, float maxW, int maxLines) {
        List<String> lines = new ArrayList<String>();
        StringBuilder cur = new StringBuilder();
        for (String w : text.split("\\s+")) {
            String test = cur.length() == 0 ? w : cur + " " + w;
            if (p.measureText(test) > maxW && cur.length() > 0) {
                lines.add(cur.toString());
                cur = new StringBuilder(w);
                if (lines.size() >= maxLines) break;
            } else {
                cur = new StringBuilder(test);
            }
        }
        if (cur.length() > 0 && lines.size() < maxLines) lines.add(cur.toString());
        return lines;
    }

    // ------------------------------------------------------------------ EGL
    private class EglCore {
        private EGLDisplay display;
        private EGLContext context;
        private EGLSurface surface;
        private int program;
        private int textureId;
        private boolean firstFrame = true;
        private final FloatBuffer quad;
        private final FloatBuffer texCoord;

        EglCore(Surface inputSurface) {
            display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
            int[] version = new int[2];
            EGL14.eglInitialize(display, version, 0, version, 1);
            int[] attribs = {
                    EGL14.EGL_RED_SIZE, 8, EGL14.EGL_GREEN_SIZE, 8,
                    EGL14.EGL_BLUE_SIZE, 8, EGL14.EGL_ALPHA_SIZE, 8,
                    EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
                    EGL14.EGL_SURFACE_TYPE, EGL14.EGL_WINDOW_BIT,
                    0x3142, 1, // EGL_RECORDABLE_ANDROID (surface de encoder)
                    EGL14.EGL_NONE
            };
            EGLConfig[] configs = new EGLConfig[1];
            int[] num = new int[1];
            EGL14.eglChooseConfig(display, attribs, 0, configs, 0, 1, num, 0);
            int[] ctxAttribs = {EGL14.EGL_CONTEXT_CLIENT_VERSION, 2, EGL14.EGL_NONE};
            context = EGL14.eglCreateContext(display, configs[0],
                    EGL14.EGL_NO_CONTEXT, ctxAttribs, 0);
            int[] surfAttribs = {EGL14.EGL_NONE};
            surface = EGL14.eglCreateWindowSurface(display, configs[0],
                    inputSurface, surfAttribs, 0);
            EGL14.eglMakeCurrent(display, surface, surface, context);

            String vs = "attribute vec4 aPos; attribute vec2 aTex; varying vec2 vTex;"
                    + "void main(){ gl_Position=aPos; vTex=aTex; }";
            String fs = "precision mediump float; varying vec2 vTex;"
                    + "uniform sampler2D uTex;"
                    + "void main(){ gl_FragColor=texture2D(uTex,vTex); }";
            program = GLES20.glCreateProgram();
            GLES20.glAttachShader(program, compile(GLES20.GL_VERTEX_SHADER, vs));
            GLES20.glAttachShader(program, compile(GLES20.GL_FRAGMENT_SHADER, fs));
            GLES20.glLinkProgram(program);
            GLES20.glUseProgram(program);

            int[] tex = new int[1];
            GLES20.glGenTextures(1, tex, 0);
            textureId = tex[0];
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, textureId);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D,
                    GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D,
                    GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D,
                    GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
            GLES20.glTexParameteri(GLES20.GL_TEXTURE_2D,
                    GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);

            quad = floatBuffer(new float[]{-1, -1, 1, -1, -1, 1, 1, 1});
            // v invertido: bitmap tem origem no topo-esquerdo
            texCoord = floatBuffer(new float[]{0, 1, 1, 1, 0, 0, 1, 0});
            GLES20.glViewport(0, 0, width, height);
        }

        private int compile(int type, String src) {
            int shader = GLES20.glCreateShader(type);
            GLES20.glShaderSource(shader, src);
            GLES20.glCompileShader(shader);
            return shader;
        }

        private FloatBuffer floatBuffer(float[] data) {
            FloatBuffer fb = ByteBuffer.allocateDirect(data.length * 4)
                    .order(ByteOrder.nativeOrder()).asFloatBuffer();
            fb.put(data).position(0);
            return fb;
        }

        void drawFrame(Bitmap frame, long ptsNs) {
            GLES20.glBindTexture(GLES20.GL_TEXTURE_2D, textureId);
            if (firstFrame) {
                GLUtils.texImage2D(GLES20.GL_TEXTURE_2D, 0, frame, 0);
                firstFrame = false;
            } else {
                GLUtils.texSubImage2D(GLES20.GL_TEXTURE_2D, 0, 0, 0, frame);
            }
            int aPos = GLES20.glGetAttribLocation(program, "aPos");
            int aTex = GLES20.glGetAttribLocation(program, "aTex");
            GLES20.glEnableVertexAttribArray(aPos);
            GLES20.glVertexAttribPointer(aPos, 2, GLES20.GL_FLOAT, false, 0, quad);
            GLES20.glEnableVertexAttribArray(aTex);
            GLES20.glVertexAttribPointer(aTex, 2, GLES20.GL_FLOAT, false, 0, texCoord);
            GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP, 0, 4);
            EGLExt.eglPresentationTimeANDROID(display, surface, ptsNs);
            EGL14.eglSwapBuffers(display, surface);
        }

        void release() {
            if (display != null) {
                EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE,
                        EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT);
                if (surface != null) EGL14.eglDestroySurface(display, surface);
                if (context != null) EGL14.eglDestroyContext(display, context);
                EGL14.eglTerminate(display);
                display = null;
            }
        }
    }
}
