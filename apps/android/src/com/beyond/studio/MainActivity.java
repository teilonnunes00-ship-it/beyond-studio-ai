package com.beyond.studio;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Color;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.MediaController;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.VideoView;

import java.io.File;
import java.io.FileInputStream;
import java.io.OutputStream;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Beyond Studio AI (Android) — gera vídeo 100% no celular:
 * roteiro local por template, imagens reais dos bancos gratuitos
 * (NASA/Wikimedia/Openverse), narração do TextToSpeech do aparelho e
 * renderização H.264/AAC com barra de progresso em %.
 */
public class MainActivity extends Activity {

    private EditText ideaInput;
    private Spinner durationSpinner;
    private Spinner formatSpinner;
    private Spinner styleSpinner;
    private Button generateBtn;
    private Button cancelBtn;
    private ProgressBar progressBar;
    private TextView progressText;
    private TextView statusText;
    private VideoView videoView;
    private Button saveBtn;
    private Button shareBtn;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final AtomicBoolean cancelled = new AtomicBoolean(false);
    private volatile boolean generating = false;
    private File lastVideo;

    private TextToSpeech tts;
    private final CountDownLatch ttsReady = new CountDownLatch(1);
    private volatile boolean ttsOk = false;
    private volatile CountDownLatch utteranceLatch;
    private volatile boolean utteranceError;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildUi();
        initTts();
    }

    @Override
    protected void onDestroy() {
        cancelled.set(true);
        if (tts != null) {
            tts.stop();
            tts.shutdown();
        }
        super.onDestroy();
    }

    // ------------------------------------------------------------------- UI
    private TextView label(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(Color.rgb(200, 200, 215));
        tv.setTextSize(14);
        tv.setPadding(0, dp(14), 0, dp(4));
        return tv;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    private Spinner spinner(String[] items) {
        Spinner sp = new Spinner(this);
        ArrayAdapter<String> adapter = new ArrayAdapter<String>(
                this, android.R.layout.simple_spinner_item, items);
        adapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        sp.setAdapter(adapter);
        sp.setBackgroundColor(Color.rgb(35, 35, 52));
        return sp;
    }

    private void buildUi() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(Color.rgb(16, 16, 28));
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(20), dp(24), dp(20), dp(24));
        scroll.addView(root);

        TextView title = new TextView(this);
        title.setText("Beyond Studio AI");
        title.setTextColor(Color.WHITE);
        title.setTextSize(28);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("Modo local: geração 100% no seu celular. "
                + "Para todos os recursos (editor, bancos, GPU), abra o Estúdio.");
        subtitle.setTextColor(Color.rgb(160, 160, 190));
        subtitle.setTextSize(14);
        subtitle.setGravity(Gravity.CENTER);
        root.addView(subtitle);

        Button studioBtn = new Button(this);
        studioBtn.setText("☁️  Estúdio conectado (todos os recursos + GPU)");
        studioBtn.setTextSize(16);
        studioBtn.setBackgroundColor(Color.rgb(22, 163, 74));
        studioBtn.setTextColor(Color.WHITE);
        LinearLayout.LayoutParams studioLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(56));
        studioLp.topMargin = dp(16);
        studioBtn.setLayoutParams(studioLp);
        studioBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                startActivity(new Intent(MainActivity.this, StudioActivity.class));
            }
        });
        root.addView(studioBtn);

        root.addView(label("Ideia / tema do vídeo"));
        ideaInput = new EditText(this);
        ideaInput.setHint("Ex.: os mistérios do sinal Wow de 1977");
        ideaInput.setTextColor(Color.WHITE);
        ideaInput.setHintTextColor(Color.rgb(120, 120, 145));
        ideaInput.setBackgroundColor(Color.rgb(35, 35, 52));
        ideaInput.setPadding(dp(12), dp(12), dp(12), dp(12));
        ideaInput.setMinLines(2);
        root.addView(ideaInput);

        root.addView(label("Duração alvo"));
        durationSpinner = spinner(new String[]{"15 segundos", "30 segundos", "60 segundos"});
        durationSpinner.setSelection(1);
        root.addView(durationSpinner);

        root.addView(label("Formato"));
        formatSpinner = spinner(new String[]{"Vertical 9:16 (reels/shorts)", "Horizontal 16:9"});
        root.addView(formatSpinner);

        root.addView(label("Estilo de legenda animada"));
        styleSpinner = spinner(new String[]{
                "Karaokê (palavra a palavra)", "Bold viral", "Cinematográfico"});
        root.addView(styleSpinner);

        generateBtn = new Button(this);
        generateBtn.setText("🎬  Gerar vídeo");
        generateBtn.setTextSize(18);
        generateBtn.setBackgroundColor(Color.rgb(124, 58, 237));
        generateBtn.setTextColor(Color.WHITE);
        LinearLayout.LayoutParams genLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(56));
        genLp.topMargin = dp(20);
        generateBtn.setLayoutParams(genLp);
        generateBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { startGeneration(); }
        });
        root.addView(generateBtn);

        progressText = new TextView(this);
        progressText.setText("");
        progressText.setTextColor(Color.WHITE);
        progressText.setTextSize(22);
        progressText.setGravity(Gravity.CENTER);
        progressText.setPadding(0, dp(18), 0, dp(4));
        root.addView(progressText);

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setMax(100);
        progressBar.setProgress(0);
        progressBar.setVisibility(View.GONE);
        root.addView(progressBar);

        statusText = new TextView(this);
        statusText.setText("");
        statusText.setTextColor(Color.rgb(180, 180, 205));
        statusText.setTextSize(14);
        statusText.setGravity(Gravity.CENTER);
        statusText.setPadding(0, dp(6), 0, 0);
        root.addView(statusText);

        cancelBtn = new Button(this);
        cancelBtn.setText("Cancelar geração");
        cancelBtn.setVisibility(View.GONE);
        cancelBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                cancelled.set(true);
                setStatus("Cancelando…");
            }
        });
        root.addView(cancelBtn);

        videoView = new VideoView(this);
        LinearLayout.LayoutParams vvLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(420));
        vvLp.topMargin = dp(18);
        videoView.setLayoutParams(vvLp);
        videoView.setVisibility(View.GONE);
        MediaController mc = new MediaController(this);
        mc.setAnchorView(videoView);
        videoView.setMediaController(mc);
        root.addView(videoView);

        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        saveBtn = new Button(this);
        saveBtn.setText("Salvar na galeria");
        saveBtn.setEnabled(false);
        saveBtn.setLayoutParams(new LinearLayout.LayoutParams(0,
                LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        saveBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { saveToGallery(); }
        });
        shareBtn = new Button(this);
        shareBtn.setText("Compartilhar");
        shareBtn.setEnabled(false);
        shareBtn.setLayoutParams(new LinearLayout.LayoutParams(0,
                LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        shareBtn.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) { shareVideo(); }
        });
        actions.addView(saveBtn);
        actions.addView(shareBtn);
        root.addView(actions);

        TextView note = new TextView(this);
        note.setText("Como funciona nesta versão: roteiro local simples a partir da ideia, "
                + "imagens reais buscadas na internet (NASA, Wikimedia e Openverse), "
                + "narração com a voz do seu aparelho e montagem usando o processador "
                + "do celular. Sem internet, o vídeo usa fundos gerados. "
                + "A velocidade depende do aparelho — mantenha o app aberto durante a geração.");
        note.setTextColor(Color.rgb(130, 130, 155));
        note.setTextSize(12);
        note.setPadding(0, dp(18), 0, 0);
        root.addView(note);

        setContentView(scroll);
    }

    private void setProgress(final int pct, final String stage) {
        ui.post(new Runnable() {
            @Override public void run() {
                progressBar.setVisibility(View.VISIBLE);
                progressBar.setProgress(pct);
                progressText.setText(pct + "%");
                statusText.setText(stage + " — faltam " + (100 - pct) + "%");
            }
        });
    }

    private void setStatus(final String text) {
        ui.post(new Runnable() {
            @Override public void run() { statusText.setText(text); }
        });
    }

    private void toast(final String text) {
        ui.post(new Runnable() {
            @Override public void run() {
                Toast.makeText(MainActivity.this, text, Toast.LENGTH_LONG).show();
            }
        });
    }

    // ------------------------------------------------------------------ TTS
    private void initTts() {
        tts = new TextToSpeech(this, new TextToSpeech.OnInitListener() {
            @Override public void onInit(int status) {
                if (status == TextToSpeech.SUCCESS) {
                    int r = tts.setLanguage(new Locale("pt", "BR"));
                    ttsOk = r != TextToSpeech.LANG_MISSING_DATA
                            && r != TextToSpeech.LANG_NOT_SUPPORTED;
                    if (!ttsOk) {
                        // tenta português genérico / padrão do aparelho
                        r = tts.setLanguage(Locale.getDefault());
                        ttsOk = r != TextToSpeech.LANG_MISSING_DATA
                                && r != TextToSpeech.LANG_NOT_SUPPORTED;
                    }
                    tts.setSpeechRate(1.0f);
                    tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override public void onStart(String id) {}
                        @Override public void onDone(String id) {
                            CountDownLatch l = utteranceLatch;
                            if (l != null) l.countDown();
                        }
                        @Override public void onError(String id) {
                            utteranceError = true;
                            CountDownLatch l = utteranceLatch;
                            if (l != null) l.countDown();
                        }
                    });
                }
                ttsReady.countDown();
            }
        });
    }

    /** Sintetiza a narração da cena; em falha, gera silêncio estimado. */
    private void synthesizeScene(Scene scene, File dir, int index) throws Exception {
        File wav = new File(dir, "scene_" + index + ".wav");
        boolean ok = false;
        if (ttsOk) {
            utteranceError = false;
            utteranceLatch = new CountDownLatch(1);
            int r = tts.synthesizeToFile(scene.narration, null, wav, "scene_" + index);
            if (r == TextToSpeech.SUCCESS) {
                ok = utteranceLatch.await(30, TimeUnit.SECONDS)
                        && !utteranceError && wav.exists() && wav.length() > 1000;
            }
        }
        if (!ok) {
            int words = scene.narration.split("\\s+").length;
            double est = Math.max(2.5, words / 2.4);
            WavUtil.writeSilence(wav, est, 44100);
        }
        scene.audioFile = wav;
        double dur = WavUtil.durationSec(wav);
        scene.durationSec = dur > 0.5 ? dur : 3.0;
    }

    // ------------------------------------------------------------- geração
    private void startGeneration() {
        if (generating) return;
        final String idea = ideaInput.getText().toString().trim();
        final int targetSec = new int[]{15, 30, 60}[durationSpinner.getSelectedItemPosition()];
        final boolean vertical = formatSpinner.getSelectedItemPosition() == 0;
        final int style = styleSpinner.getSelectedItemPosition();

        generating = true;
        cancelled.set(false);
        generateBtn.setEnabled(false);
        saveBtn.setEnabled(false);
        shareBtn.setEnabled(false);
        cancelBtn.setVisibility(View.VISIBLE);
        videoView.setVisibility(View.GONE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        setProgress(0, "Começando");

        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    generate(idea, targetSec, vertical, style);
                } catch (InterruptedException e) {
                    setStatus("Geração cancelada.");
                    ui.post(new Runnable() {
                        @Override public void run() { progressText.setText(""); }
                    });
                } catch (final Exception e) {
                    setStatus("Erro: " + e.getMessage());
                    toast("Erro ao gerar: " + e.getMessage());
                } finally {
                    generating = false;
                    ui.post(new Runnable() {
                        @Override public void run() {
                            generateBtn.setEnabled(true);
                            cancelBtn.setVisibility(View.GONE);
                            getWindow().clearFlags(
                                    WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        }
                    });
                }
            }
        }, "beyond-generate").start();
    }

    private void checkCancelled() throws InterruptedException {
        if (cancelled.get()) throw new InterruptedException("cancelado");
    }

    private void generate(String idea, int targetSec, boolean vertical, int style)
            throws Exception {
        int width = vertical ? 720 : 1280;
        int height = vertical ? 1280 : 720;

        setProgress(2, "Escrevendo o roteiro");
        List<Scene> scenes = ScriptGen.generate(idea, targetSec);
        checkCancelled();

        // imagens reais da internet (bancos gratuitos sem chave)
        for (int i = 0; i < scenes.size(); i++) {
            checkCancelled();
            setProgress(3 + (int) (17.0 * i / scenes.size()),
                    "Buscando imagem da cena " + (i + 1) + "/" + scenes.size()
                            + " na internet");
            Scene s = scenes.get(i);
            ImageSearch.Result r = ImageSearch.fetch(s.imageQuery, i * 7 + 1, width, height);
            if (r != null) {
                s.image = r.bitmap;
                s.imageCredit = r.credit;
            }
        }
        setProgress(20, "Imagens prontas");

        // narração com a voz do aparelho
        ttsReady.await(10, TimeUnit.SECONDS);
        File workDir = new File(getCacheDir(), "render");
        if (!workDir.exists()) workDir.mkdirs();
        for (int i = 0; i < scenes.size(); i++) {
            checkCancelled();
            setProgress(20 + (int) (10.0 * i / scenes.size()),
                    "Narrando cena " + (i + 1) + "/" + scenes.size()
                            + (ttsOk ? " com a voz do aparelho" : " (voz indisponível)"));
            synthesizeScene(scenes.get(i), workDir, i);
        }
        setProgress(30, "Narração pronta");

        File outDir = new File(getExternalFilesDir(null), "videos");
        if (!outDir.exists()) outDir.mkdirs();
        final File out = new File(outDir,
                "beyond-" + System.currentTimeMillis() + ".mp4");

        VideoRenderer renderer = new VideoRenderer(
                this, width, height, style, ScriptGen.titleFor(idea));
        try {
            renderer.render(scenes, out, new VideoRenderer.Progress() {
            @Override public void onProgress(int pct, String stage) {
                // renderização ocupa 30%..99% da barra geral
                setProgress(30 + (int) (pct * 0.69), stage);
            }
                @Override public boolean isCancelled() {
                    return cancelled.get();
                }
            });
        } catch (Exception e) {
            if (out.exists()) out.delete();
            throw e;
        } finally {
            for (Scene s : scenes) {
                if (s.image != null && !s.image.isRecycled()) s.image.recycle();
            }
        }

        lastVideo = out;
        setProgress(100, "Vídeo pronto! 🎉");
        ui.post(new Runnable() {
            @Override public void run() {
                videoView.setVisibility(View.VISIBLE);
                videoView.setVideoPath(out.getAbsolutePath());
                videoView.start();
                saveBtn.setEnabled(true);
                shareBtn.setEnabled(true);
            }
        });
        toast("Vídeo gerado no seu celular!");
    }

    // ------------------------------------------------------- salvar/partilhar
    private void saveToGallery() {
        if (lastVideo == null || !lastVideo.exists()) return;
        new Thread(new Runnable() {
            @Override public void run() {
                try {
                    String name = lastVideo.getName();
                    ContentValues values = new ContentValues();
                    values.put(MediaStore.Video.Media.DISPLAY_NAME, name);
                    values.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
                    values.put(MediaStore.Video.Media.RELATIVE_PATH,
                            Environment.DIRECTORY_MOVIES + "/BeyondStudioAI");
                    values.put(MediaStore.Video.Media.IS_PENDING, 1);
                    Uri uri = getContentResolver().insert(
                            MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values);
                    if (uri == null) throw new Exception("MediaStore recusou");
                    OutputStream os = getContentResolver().openOutputStream(uri);
                    FileInputStream in = new FileInputStream(lastVideo);
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) > 0) os.write(buf, 0, n);
                    in.close();
                    os.close();
                    values.clear();
                    values.put(MediaStore.Video.Media.IS_PENDING, 0);
                    getContentResolver().update(uri, values, null, null);
                    MediaScannerConnection.scanFile(MainActivity.this,
                            new String[]{lastVideo.getAbsolutePath()}, null, null);
                    toast("Salvo na galeria (Movies/BeyondStudioAI) ✅");
                } catch (Exception e) {
                    toast("Erro ao salvar: " + e.getMessage());
                }
            }
        }).start();
    }

    private void shareVideo() {
        if (lastVideo == null || !lastVideo.exists()) return;
        Uri uri = Uri.parse("content://com.beyond.studio.fileprovider/"
                + lastVideo.getName());
        Intent intent = new Intent(Intent.ACTION_SEND);
        intent.setType("video/mp4");
        intent.putExtra(Intent.EXTRA_STREAM, uri);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(Intent.createChooser(intent, "Compartilhar vídeo"));
    }
}
