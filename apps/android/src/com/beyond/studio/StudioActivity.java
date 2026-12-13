package com.beyond.studio;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.View;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.MediaController;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.VideoView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileInputStream;
import java.io.OutputStream;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Modo Estúdio conectado (v4): acessa TODOS os recursos do backend
 * Beyond — produções/agentes, editor de timeline, legendas animadas,
 * bancos livres, modelos e controle da GPU RunPod (ligar/desligar).
 * O backend local é o controlador; com a GPU pronta o app troca para
 * a URL do Pod (versão forte). Ao ligar, o cartão GPU vira um
 * auxiliar de ligação: checklist de etapas (criar Pod → ligar →
 * instalar versão forte → baixar modelos → pronta) com spinner na
 * etapa atual, barra de progresso %, cronômetro, custo e saldo,
 * acompanhando o campo "stage" do backend a cada ~5s.
 */
public class StudioActivity extends Activity {

    // URL temporária do túnel atual (muda a cada reinício do servidor;
    // editável na tela de conexão).
    static final String DEFAULT_CONTROLLER_URL =
            "https://w66qx4pjv6m8ipd3.hostc.app";

    private final Handler ui = new Handler(Looper.getMainLooper());
    private SharedPreferences prefs;
    private ApiClient controller;   // sempre o controlador (GPU/status)
    private ApiClient api;          // servidor ativo (controlador ou Pod)
    private boolean onPod = false;
    private JSONObject gpuStatus;
    private long gpuStatusAtMs = 0;
    private long gpuLastRefreshMs = 0;
    private boolean gpuRefreshInFlight = false;
    private boolean gpuConnectInFlight = false;
    private boolean gpuHomeVisible = false;
    private boolean gpuStartingLocal = false; // tocou Ligar nesta sessão
    private boolean gpuWasStarting = false;   // viu a GPU ligando
    private int gpuLastStep = -1;             // última etapa conhecida
    private String gpuConnError = "";         // falha transitória de status
    private String gpuBusyLabel = null;       // ação ligar/desligar em curso
    private Runnable poller;
    private String currentProductionId;
    private File downloadedVideo;

    private static final int BG = Color.rgb(16, 16, 28);
    private static final int CARD = Color.rgb(35, 35, 52);
    private static final int ACCENT = Color.rgb(124, 58, 237);
    private static final int GREEN = Color.rgb(22, 163, 74);
    private static final int RED = Color.rgb(220, 38, 38);
    private static final int MUTED = Color.rgb(170, 170, 195);

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("beyond", MODE_PRIVATE);
        String url = prefs.getString("controllerUrl", DEFAULT_CONTROLLER_URL);
        controller = new ApiClient(url, prefs.getString("controllerToken", ""));
        api = controller;
        if (controller.token.isEmpty()) {
            showConnection();
        } else {
            showHome();
            refreshGpu(false);
        }
    }

    @Override
    protected void onDestroy() {
        stopPolling();
        super.onDestroy();
    }

    // ------------------------------------------------------------ helpers UI
    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    private LinearLayout screen(String title) {
        stopPolling();
        gpuHomeVisible = false;
        gpuCardText = null;
        gpuToggleBtn = null;
        gpuPanel = null;
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(18), dp(20), dp(18), dp(28));
        scroll.addView(root);
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(Color.WHITE);
        t.setTextSize(24);
        root.addView(t);
        setContentView(scroll);
        return root;
    }

    private TextView label(LinearLayout root, String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(MUTED);
        tv.setTextSize(14);
        tv.setPadding(0, dp(14), 0, dp(4));
        root.addView(tv);
        return tv;
    }

    private TextView text(LinearLayout root, String s, int size, int color) {
        TextView tv = new TextView(this);
        tv.setText(s);
        tv.setTextColor(color);
        tv.setTextSize(size);
        tv.setPadding(0, dp(4), 0, dp(4));
        root.addView(tv);
        return tv;
    }

    private EditText input(LinearLayout root, String hint, String value) {
        EditText et = new EditText(this);
        et.setHint(hint);
        et.setText(value == null ? "" : value);
        et.setTextColor(Color.WHITE);
        et.setHintTextColor(Color.rgb(120, 120, 145));
        et.setBackgroundColor(CARD);
        et.setPadding(dp(12), dp(12), dp(12), dp(12));
        root.addView(et);
        return et;
    }

    private Spinner spinner(LinearLayout root, String[] items) {
        Spinner sp = new Spinner(this);
        ArrayAdapter<String> a = new ArrayAdapter<String>(
                this, android.R.layout.simple_spinner_item, items);
        a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        sp.setAdapter(a);
        sp.setBackgroundColor(CARD);
        root.addView(sp);
        return sp;
    }

    private Button button(LinearLayout root, String label, int color,
                          View.OnClickListener click) {
        Button b = new Button(this);
        b.setText(label);
        b.setTextColor(Color.WHITE);
        b.setBackgroundColor(color);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(52));
        lp.topMargin = dp(10);
        b.setLayoutParams(lp);
        b.setOnClickListener(click);
        root.addView(b);
        return b;
    }

    private void toast(final String s) {
        ui.post(new Runnable() {
            @Override public void run() {
                Toast.makeText(StudioActivity.this, s, Toast.LENGTH_LONG).show();
            }
        });
    }

    private void runAsync(final Runnable work) {
        new Thread(work, "beyond-studio").start();
    }

    private interface AsyncTask { void run() throws Exception; }

    /** Executa com tratamento de erro de rede/servidor (mensagem clara). */
    private void async(final AsyncTask task) {
        runAsync(new Runnable() {
            @Override public void run() {
                try {
                    task.run();
                } catch (ApiClient.ApiException e) {
                    toast(e.getMessage());
                } catch (Exception e) {
                    toast("Sem conexão com o servidor. Confira a internet e "
                            + "se o túnel/servidor está de pé, depois toque "
                            + "em Reconectar. (" + e.getMessage() + ")");
                }
            }
        });
    }

    /** Toast a cada retry de conexão (502/rede) das ações críticas. */
    private ApiClient.RetryListener retryToast() {
        return new ApiClient.RetryListener() {
            @Override public void onRetry(int attempt, int total) {
                toast("Conexão caiu, tentando de novo ("
                        + attempt + "/" + total + ")…");
            }
        };
    }

    /**
     * Se a URL salva (túnel antigo) morreu e difere da embutida nesta
     * versão do app, troca para a embutida e devolve true p/ tentar de novo.
     */
    private boolean fallbackToDefaultUrl() {
        if (DEFAULT_CONTROLLER_URL.equals(controller.baseUrl)) return false;
        controller = new ApiClient(DEFAULT_CONTROLLER_URL, controller.token);
        if (!onPod) api = controller;
        prefs.edit().putString("controllerUrl", DEFAULT_CONTROLLER_URL)
                .apply();
        toast("Endereço do servidor atualizado automaticamente.");
        return true;
    }

    private void stopPolling() {
        if (poller != null) {
            ui.removeCallbacks(poller);
            poller = null;
        }
    }

    private void pollEvery(final long ms, final Runnable r) {
        stopPolling();
        poller = new Runnable() {
            @Override public void run() {
                r.run();
                ui.postDelayed(this, ms);
            }
        };
        ui.postDelayed(poller, ms);
    }

    private static String enc(String s) {
        try {
            return URLEncoder.encode(s, "UTF-8");
        } catch (Exception e) {
            return s;
        }
    }

    // ------------------------------------------------------------- conexão
    private void showConnection() {
        final LinearLayout root = screen("Estúdio conectado");
        text(root, "Conecte no servidor do Beyond Studio para usar todos os "
                + "recursos: produções, editor, legendas, bancos e GPU. "
                + "A URL do túnel é temporária — se mudar, cole a nova aqui.",
                14, MUTED);
        label(root, "URL do servidor (controlador)");
        final EditText urlIn = input(root, "https://…",
                prefs.getString("controllerUrl", DEFAULT_CONTROLLER_URL));
        label(root, "E-mail");
        final EditText emailIn = input(root, "teilon@beyond.local",
                prefs.getString("email", "teilon@beyond.local"));
        label(root, "Senha");
        final EditText passIn = input(root, "sua senha de teste", "");
        passIn.setInputType(129); // password
        final TextView status = text(root, "", 14, MUTED);

        button(root, "Testar conexão", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) {
                final String url = ApiClient.normalize(urlIn.getText().toString());
                status.setText("Testando…");
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        ApiClient tc = new ApiClient(url, "");
                        tc.retryListener = retryToast();
                        JSONObject h = tc.getObjResilient("/api/health");
                        final String msg = "Servidor OK: "
                                + h.optString("service") + " v"
                                + h.optString("version");
                        ui.post(new Runnable() {
                            @Override public void run() { status.setText(msg); }
                        });
                    }
                });
            }
        });
        button(root, "Entrar", ACCENT, new View.OnClickListener() {
            @Override public void onClick(View v) {
                final String url = ApiClient.normalize(urlIn.getText().toString());
                final String email = emailIn.getText().toString().trim();
                final String pass = passIn.getText().toString();
                status.setText("Entrando…");
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        try {
                            loginTo(url, email, pass, true);
                        } catch (Exception e) {
                            if (url.equals(DEFAULT_CONTROLLER_URL)) throw e;
                            toast("Endereço antigo não respondeu; "
                                    + "tentando o novo…");
                            loginTo(DEFAULT_CONTROLLER_URL, email, pass, true);
                        }
                        ui.post(new Runnable() {
                            @Override public void run() {
                                showHome();
                                refreshGpu(false);
                            }
                        });
                    }
                });
            }
        });
        button(root, "Voltar (modo local no celular)", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { finish(); }
                });
    }

    /** Login num servidor; se for o controlador, salva a sessão. */
    private String loginTo(String url, String email, String pass,
                           boolean isController) throws Exception {
        JSONObject body = new JSONObject();
        body.put("email", email);
        body.put("password", pass);
        ApiClient client = new ApiClient(url, "");
        client.retryListener = retryToast();
        JSONObject r = client.postResilient("/api/auth/login", body);
        String token = r.getString("token");
        if (isController) {
            controller = new ApiClient(url, token);
            api = controller;
            onPod = false;
            prefs.edit()
                    .putString("controllerUrl", url)
                    .putString("controllerToken", token)
                    .putString("email", email)
                    .putString("password", pass)
                    .apply();
        }
        return token;
    }

    // ---------------------------------------------------------------- home
    private TextView gpuCardText;
    private TextView gpuTitleText;
    private Button gpuToggleBtn;
    private Button gpuUseBtn;
    private LinearLayout gpuPanel;          // auxiliar de ligação
    private TextView gpuStageText;          // stage_label do backend
    private TextView gpuDetailText;         // detail em português
    private TextView gpuTimerText;          // cronômetro · custo · saldo
    private ProgressBar gpuProgress;        // barra % (ou indeterminada)
    private TextView gpuPctText;
    private final TextView[] gpuStepTexts = new TextView[5];
    private final ProgressBar[] gpuStepSpinners = new ProgressBar[5];

    private static final String[] GPU_STEPS = {
            "1. Criando o Pod",
            "2. Ligando a GPU",
            "3. Instalando a versão forte",
            "4. Baixando modelos de IA",
            "5. GPU pronta",
    };

    private void showHome() {
        LinearLayout root = screen("Beyond Studio AI");
        text(root, onPod
                ? "🟢 Gerando na GPU — versão forte ativa"
                : "Servidor: controlador (sem GPU). Ligue a GPU para gerar "
                        + "com Wan/FLUX direto no Pod.", 14, MUTED);

        gpuTitleText = label(root,
                "GPU RunPod — RTX 4090 Community · US$ 0,34/h");
        gpuCardText = text(root, "Consultando status da GPU…", 15, Color.WHITE);

        // Auxiliar de ligação: checklist de etapas + progresso.
        gpuPanel = new LinearLayout(this);
        gpuPanel.setOrientation(LinearLayout.VERTICAL);
        gpuPanel.setBackgroundColor(CARD);
        gpuPanel.setPadding(dp(14), dp(10), dp(14), dp(12));
        LinearLayout.LayoutParams panelLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        panelLp.topMargin = dp(8);
        gpuPanel.setLayoutParams(panelLp);
        gpuPanel.setVisibility(View.GONE);
        root.addView(gpuPanel);

        gpuStageText = new TextView(this);
        gpuStageText.setTextColor(Color.WHITE);
        gpuStageText.setTextSize(16);
        gpuPanel.addView(gpuStageText);

        for (int i = 0; i < GPU_STEPS.length; i++) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(0, dp(3), 0, dp(3));
            ProgressBar spinner = new ProgressBar(this);
            spinner.setIndeterminate(true);
            spinner.setLayoutParams(new LinearLayout.LayoutParams(
                    dp(22), dp(22)));
            spinner.setVisibility(View.INVISIBLE);
            row.addView(spinner);
            gpuStepSpinners[i] = spinner;
            TextView step = new TextView(this);
            step.setText(GPU_STEPS[i]);
            step.setTextColor(MUTED);
            step.setTextSize(15);
            step.setPadding(dp(8), 0, 0, 0);
            row.addView(step);
            gpuStepTexts[i] = step;
            gpuPanel.addView(row);
        }

        LinearLayout barRow = new LinearLayout(this);
        barRow.setOrientation(LinearLayout.HORIZONTAL);
        barRow.setGravity(Gravity.CENTER_VERTICAL);
        barRow.setPadding(0, dp(8), 0, 0);
        gpuProgress = new ProgressBar(this, null,
                android.R.attr.progressBarStyleHorizontal);
        gpuProgress.setMax(100);
        gpuProgress.setLayoutParams(new LinearLayout.LayoutParams(
                0, dp(14), 1f));
        barRow.addView(gpuProgress);
        gpuPctText = new TextView(this);
        gpuPctText.setTextColor(Color.WHITE);
        gpuPctText.setTextSize(15);
        gpuPctText.setPadding(dp(10), 0, 0, 0);
        barRow.addView(gpuPctText);
        gpuPanel.addView(barRow);

        gpuDetailText = new TextView(this);
        gpuDetailText.setTextColor(MUTED);
        gpuDetailText.setTextSize(14);
        gpuDetailText.setPadding(0, dp(8), 0, 0);
        gpuPanel.addView(gpuDetailText);

        gpuTimerText = new TextView(this);
        gpuTimerText.setTextColor(Color.WHITE);
        gpuTimerText.setTextSize(14);
        gpuTimerText.setPadding(0, dp(4), 0, 0);
        gpuPanel.addView(gpuTimerText);

        gpuUseBtn = button(root, "▶ Usar o estúdio na GPU (versão forte)",
                ACCENT, new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        connectToPod(true);
                    }
                });
        gpuUseBtn.setVisibility(View.GONE);
        gpuToggleBtn = button(root, "GPU", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { onGpuToggle(); }
        });
        button(root, "Atualizar status da GPU", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { refreshGpu(true); }
        });

        label(root, "Estúdio");
        button(root, "🎬 Nova produção", ACCENT, new View.OnClickListener() {
            @Override public void onClick(View v) { showCreate(); }
        });
        button(root, "📂 Minhas produções", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showProductions(); }
        });
        button(root, "🏦 Bancos livres (vídeo/imagem)", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { showBanks(null, null); }
                });
        button(root, "🤖 Modelos por etapa", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showModels(); }
        });
        if (onPod) {
            button(root, "Voltar ao controlador (sem GPU)", CARD,
                    new View.OnClickListener() {
                        @Override public void onClick(View v) {
                            api = controller;
                            onPod = false;
                            gpuWasStarting = false; // não voltar sozinho
                            showHome();
                            refreshGpu(false);
                        }
                    });
        }
        button(root, "🔌 Conexão / trocar servidor", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { showConnection(); }
                });
        button(root, "Modo local no celular (offline)", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { finish(); }
                });
        gpuHomeVisible = true;
        updateGpuCard();
        // Relógio local de 1s (cronômetro/custo) + status a cada ~5s
        // só enquanto a GPU está ligando (não em ready/off/error).
        pollEvery(1000, new Runnable() {
            @Override public void run() {
                updateGpuCard();
                if ((gpuIsTransitioning() || gpuStatus == null)
                        && System.currentTimeMillis() - gpuLastRefreshMs
                                >= 5000) {
                    refreshGpu(false);
                }
            }
        });
    }

    /** Etapa atual do backend; deriva de "state" se o servidor for antigo. */
    private String gpuStage() {
        if (gpuStatus == null) return gpuStartingLocal ? "creating" : "";
        String stage = gpuStatus.optString("stage", "");
        if (!stage.isEmpty()) return stage;
        String state = gpuStatus.optString("state", "");
        if ("starting".equals(state)) return "starting";
        return state; // off / ready / error / no_key
    }

    private boolean gpuIsTransitioning() {
        if (gpuStartingLocal) return true;
        String stage = gpuStage();
        return "creating".equals(stage) || "starting".equals(stage)
                || "installing".equals(stage)
                || "downloading_models".equals(stage);
    }

    /** Índice 0-4 da etapa no checklist, ou -1 (off/error/no_key). */
    private static int gpuStepIndex(String stage) {
        if ("creating".equals(stage)) return 0;
        if ("starting".equals(stage)) return 1;
        if ("installing".equals(stage)) return 2;
        if ("downloading_models".equals(stage)) return 3;
        if ("ready".equals(stage)) return 4;
        return -1;
    }

    /** Texto limpo p/ tela: nunca JSON cru, nunca vazio gigante. */
    private static String cleanDetail(String s) {
        if (s == null) return "";
        s = s.trim();
        if (s.startsWith("{") || s.startsWith("[")) {
            try {
                JSONObject o = new JSONObject(s);
                String d = o.optString("detail", "");
                if (d.isEmpty()) d = o.optString("message", "");
                if (!d.isEmpty() && !d.trim().startsWith("{")) return d.trim();
            } catch (Exception ignored) { }
            return "O servidor respondeu de um jeito inesperado. "
                    + "Toque em Tentar de novo.";
        }
        if (s.length() > 300) s = s.substring(0, 300) + "…";
        return s;
    }

    private void updateGpuCard() {
        if (gpuCardText == null || gpuToggleBtn == null) return;
        if (gpuStatus == null && !gpuStartingLocal) {
            gpuCardText.setText("Consultando status da GPU…");
            gpuToggleBtn.setText("…");
            gpuToggleBtn.setEnabled(false);
            if (gpuPanel != null) gpuPanel.setVisibility(View.GONE);
            if (gpuUseBtn != null) gpuUseBtn.setVisibility(View.GONE);
            return;
        }
        String state = gpuStatus == null ? "starting"
                : gpuStatus.optString("state", "?");
        String stage = gpuStage();
        int step = gpuStepIndex(stage);
        if (step >= 0 && step < 4) gpuLastStep = step;
        boolean transitioning = gpuIsTransitioning();
        boolean ready = "ready".equals(state) || "ready".equals(stage);
        boolean error = "error".equals(state) || "error".equals(stage);
        double price = gpuStatus == null ? 0.34
                : gpuStatus.optDouble("price_usd_hour", 0.34);
        if (price <= 0) price = 0.34;
        String gpuName = gpuStatus == null ? "RTX 4090 Community"
                : gpuStatus.optString("gpu", "RTX 4090 Community");
        if (gpuName.isEmpty()) gpuName = "RTX 4090 Community";
        long baseSecs = gpuStatus == null ? 0
                : gpuStatus.optLong("session_seconds", 0);
        long secs = baseSecs + (gpuStatusAtMs > 0
                ? Math.max(0, (System.currentTimeMillis() - gpuStatusAtMs)
                        / 1000) : 0);
        double cost = (gpuStatus == null ? 0
                : gpuStatus.optDouble("session_cost_usd", 0))
                + Math.max(0, secs - baseSecs) / 3600.0 * price;
        String balance = (gpuStatus == null
                || gpuStatus.isNull("balance_usd")) ? ""
                : String.format(Locale.US, " · saldo US$ %.2f",
                        gpuStatus.optDouble("balance_usd"));
        String stageLabel = gpuStatus == null ? "Criando o Pod…"
                : cleanDetail(gpuStatus.optString("stage_label", ""));
        String detail = gpuStatus == null
                ? "Enviando o pedido para ligar a GPU…"
                : cleanDetail(gpuStatus.optString("detail", ""));
        if (!gpuConnError.isEmpty() && transitioning) {
            detail = gpuConnError;
        }
        if (gpuTitleText != null) {
            gpuTitleText.setText(String.format(Locale.US,
                    "GPU RunPod — %s · US$ %.2f/h", gpuName, price));
        }

        // Painel auxiliar: visível ligando, pronta ou em erro.
        boolean showPanel = transitioning || ready || error;
        if (gpuPanel != null) {
            gpuPanel.setVisibility(showPanel ? View.VISIBLE : View.GONE);
        }
        if (showPanel && gpuStageText != null) {
            if (ready) {
                gpuStageText.setText("🟢 GPU pronta!");
                gpuStageText.setTextColor(Color.rgb(74, 222, 128));
            } else if (error) {
                gpuStageText.setText(stageLabel.isEmpty()
                        ? "🔴 Algo deu errado ao ligar a GPU"
                        : "🔴 " + stageLabel);
                gpuStageText.setTextColor(Color.rgb(248, 113, 113));
            } else {
                gpuStageText.setText("🟡 " + (stageLabel.isEmpty()
                        ? "Ligando a GPU…" : stageLabel));
                gpuStageText.setTextColor(Color.WHITE);
            }
            for (int i = 0; i < GPU_STEPS.length; i++) {
                TextView tv = gpuStepTexts[i];
                ProgressBar sp = gpuStepSpinners[i];
                if (tv == null) continue;
                boolean done = ready || (step >= 0 && i < step)
                        || (error && gpuLastStep >= 0 && i < gpuLastStep);
                boolean current = transitioning && i == Math.max(step, 0);
                boolean failed = error && i == gpuLastStep;
                tv.setText((done ? "✅ " : failed ? "❌ " : current ? "▶ "
                        : "○ ") + GPU_STEPS[i]);
                tv.setTextColor(done ? Color.rgb(74, 222, 128)
                        : failed ? Color.rgb(248, 113, 113)
                        : current ? Color.WHITE : MUTED);
                if (sp != null) {
                    sp.setVisibility(current ? View.VISIBLE
                            : View.INVISIBLE);
                }
            }
            Integer pct = null;
            if (gpuStatus != null && !gpuStatus.isNull("progress_pct")) {
                pct = Math.max(0, Math.min(100,
                        gpuStatus.optInt("progress_pct", 0)));
            }
            if (ready) pct = Integer.valueOf(100);
            if (gpuProgress != null) {
                if (pct == null) {
                    gpuProgress.setIndeterminate(true);
                } else {
                    gpuProgress.setIndeterminate(false);
                    gpuProgress.setProgress(pct.intValue());
                }
            }
            if (gpuPctText != null) {
                gpuPctText.setText(pct == null ? "…" : pct + "%");
            }
            if (gpuDetailText != null) {
                gpuDetailText.setText(detail);
                gpuDetailText.setVisibility(detail.isEmpty()
                        ? View.GONE : View.VISIBLE);
                gpuDetailText.setTextColor(error
                        ? Color.rgb(248, 113, 113) : MUTED);
            }
            if (gpuTimerText != null) {
                gpuTimerText.setText(String.format(Locale.US,
                        "⏱ %02d:%02d:%02d · custo acumulado US$ %.2f%s",
                        secs / 3600, (secs % 3600) / 60, secs % 60,
                        cost, balance));
            }
        }
        if (gpuUseBtn != null) {
            gpuUseBtn.setVisibility(ready && !onPod
                    ? View.VISIBLE : View.GONE);
            gpuUseBtn.setEnabled(!gpuConnectInFlight);
            gpuUseBtn.setText(gpuConnectInFlight
                    ? "Conectando na GPU…"
                    : "▶ Usar o estúdio na GPU (versão forte)");
        }

        if ("no_key".equals(state) || "no_key".equals(stage)) {
            String instructions = gpuStatus == null ? ""
                    : cleanDetail(gpuStatus.optString("instructions", ""));
            gpuCardText.setText("⚠️ " + (instructions.isEmpty()
                    ? detail : instructions));
            gpuToggleBtn.setText("Colar chave do RunPod");
            gpuToggleBtn.setBackgroundColor(ACCENT);
            gpuToggleBtn.setEnabled(true);
        } else if (ready) {
            gpuCardText.setText("🟢 GPU pronta"
                    + (onPod ? " — você já está usando a versão forte"
                            : " — toque abaixo para usar o estúdio nela")
                    + String.format(Locale.US,
                            "\nSessão: %02d:%02d:%02d · custo US$ %.2f%s",
                            secs / 3600, (secs % 3600) / 60, secs % 60,
                            cost, balance));
            gpuToggleBtn.setText("⏻ DESLIGAR GPU (parar de cobrar)");
            gpuToggleBtn.setBackgroundColor(RED);
            gpuToggleBtn.setEnabled(true);
        } else if (transitioning) {
            gpuCardText.setText("🟡 Ligando a GPU — acompanhe as etapas "
                    + "abaixo. Pode levar alguns minutos na primeira vez "
                    + "(instalação + modelos).");
            gpuToggleBtn.setText("⏻ DESLIGAR GPU (cancelar e parar de cobrar)");
            gpuToggleBtn.setBackgroundColor(RED);
            gpuToggleBtn.setEnabled(true);
        } else if (error) {
            gpuCardText.setText("🔴 Não consegui ligar a GPU."
                    + (detail.isEmpty() ? "" : "\n" + detail)
                    + balance);
            gpuToggleBtn.setText("↻ Tentar de novo");
            gpuToggleBtn.setBackgroundColor(GREEN);
            gpuToggleBtn.setEnabled(true);
        } else {
            gpuCardText.setText(String.format(Locale.US,
                    "⚪ GPU desligada — US$ 0,00/h%s", balance)
                    + (detail.isEmpty() ? "" : "\n" + detail));
            gpuToggleBtn.setText(String.format(Locale.US,
                    "⏻ Ligar GPU (US$ %.2f/h)", price));
            gpuToggleBtn.setBackgroundColor(GREEN);
            gpuToggleBtn.setEnabled(true);
        }
        if (gpuBusyLabel != null) {
            gpuToggleBtn.setText(gpuBusyLabel);
            gpuToggleBtn.setEnabled(false);
        }
    }

    private void refreshGpu(final boolean announce) {
        if (gpuRefreshInFlight) return;
        gpuRefreshInFlight = true;
        gpuLastRefreshMs = System.currentTimeMillis();
        runAsync(new Runnable() {
            @Override public void run() {
                try {
                    controller.retryListener = retryToast();
                    JSONObject st;
                    try {
                        st = controller.getObjResilient("/api/gpu/status");
                    } catch (Exception e) {
                        if (!fallbackToDefaultUrl()) throw e;
                        controller.retryListener = retryToast();
                        st = controller.getObjResilient("/api/gpu/status");
                    }
                    applyGpuStatus(st);
                    gpuConnError = "";
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                    // Ligou acompanhando pelo app: entra na versão forte
                    // sozinho. Se a GPU já estava pronta ao abrir (ou o
                    // usuário voltou ao controlador), quem troca é o
                    // botão "Usar o estúdio na GPU".
                    if ("ready".equals(st.optString("state")) && !onPod
                            && gpuWasStarting
                            && !st.isNull("pod_url")) {
                        gpuWasStarting = false;
                        connectToPod(announce);
                    }
                } catch (Exception e) {
                    // Falha transitória de status não vira "erro da GPU":
                    // mantém o painel e o polling tenta de novo em ~5s.
                    gpuConnError = "Conexão com o servidor caiu por um "
                            + "instante; tentando de novo…";
                    gpuLastRefreshMs = System.currentTimeMillis();
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                    if (announce) {
                        toast(cleanDetail(e.getMessage()));
                    }
                } finally {
                    gpuRefreshInFlight = false;
                }
            }
        });
    }

    /** Guarda um status vindo do backend e atualiza flags de transição. */
    private void applyGpuStatus(JSONObject st) {
        gpuStatus = st;
        gpuStatusAtMs = System.currentTimeMillis();
        String stage = st.optString("stage", "");
        String state = st.optString("state", "");
        if ("creating".equals(stage) || "starting".equals(stage)
                || "installing".equals(stage)
                || "downloading_models".equals(stage)
                || "starting".equals(state)) {
            gpuWasStarting = true;
            gpuStartingLocal = false; // o backend já assumiu a ligação
        } else if ("off".equals(state) || "error".equals(state)
                || "no_key".equals(state)) {
            gpuStartingLocal = false;
            if (!"error".equals(state)) gpuWasStarting = false;
        }
    }

    /** Troca o servidor ativo para o Pod (versão forte). */
    private void connectToPod(final boolean announce) {
        if (gpuConnectInFlight || onPod) return;
        if (gpuStatus == null || gpuStatus.isNull("pod_url")) {
            if (announce) toast("A GPU ainda não informou o endereço "
                    + "do Pod. Atualize o status e tente de novo.");
            return;
        }
        final String podUrl = gpuStatus.optString("pod_url", "");
        if (podUrl.isEmpty()) return;
        gpuConnectInFlight = true;
        ui.post(new Runnable() {
            @Override public void run() { updateGpuCard(); }
        });
        runAsync(new Runnable() {
            @Override public void run() {
                try {
                    String token = loginTo(podUrl,
                            prefs.getString("email", ""),
                            prefs.getString("password", ""), false);
                    api = new ApiClient(podUrl, token);
                    onPod = true;
                    gpuWasStarting = false;
                    toast("GPU pronta! App conectado na versão forte "
                            + "do Pod 🟢");
                    ui.post(new Runnable() {
                        @Override public void run() {
                            if (gpuHomeVisible) showHome();
                            else updateGpuCard();
                        }
                    });
                } catch (Exception e) {
                    toast("GPU pronta, mas o login no Pod falhou: "
                            + cleanDetail(e.getMessage())
                            + " Toque em \"Usar o estúdio na GPU\" "
                            + "para tentar de novo.");
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                } finally {
                    gpuConnectInFlight = false;
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                }
            }
        });
    }

    private void setGpuBtnBusy(final String label) {
        gpuBusyLabel = label;
        ui.post(new Runnable() {
            @Override public void run() { updateGpuCard(); }
        });
    }

    private void clearGpuBusy() {
        gpuBusyLabel = null;
        ui.post(new Runnable() {
            @Override public void run() { updateGpuCard(); }
        });
    }

    /** Ligar/desligar com retry (5x) e fallback de URL; sempre reabilita. */
    private JSONObject gpuActionResilient(String path) throws Exception {
        try {
            controller.retryListener = retryToast();
            try {
                return controller.postResilient(path, null);
            } catch (Exception e) {
                if (!fallbackToDefaultUrl()) throw e;
                controller.retryListener = retryToast();
                return controller.postResilient(path, null);
            }
        } finally {
            ui.post(new Runnable() {
                @Override public void run() { updateGpuCard(); }
            });
        }
    }

    private void onGpuToggle() {
        if (gpuStatus == null && !gpuStartingLocal) return;
        String state = gpuStatus == null ? "starting"
                : gpuStatus.optString("state", "");
        String stage = gpuStage();
        if ("no_key".equals(state) || "no_key".equals(stage)) {
            showGpuKeyDialog();
        } else if ("ready".equals(state) || gpuIsTransitioning()) {
            confirm("Desligar a GPU?",
                    "O Pod para e a cobrança por hora acaba. "
                            + "Modelos e produções ficam salvos no volume.",
                    new Runnable() {
                        @Override public void run() {
                            setGpuBtnBusy("Desligando…");
                            runAsync(new Runnable() {
                                @Override public void run() {
                                    try {
                                        JSONObject r = gpuActionResilient(
                                                "/api/gpu/stop");
                                        applyGpuStatus(r);
                                        gpuWasStarting = false;
                                        gpuStartingLocal = false;
                                        toast(cleanDetail(r.optString(
                                                "detail",
                                                "GPU desligada")));
                                        if (onPod) {
                                            api = controller;
                                            onPod = false;
                                        }
                                        ui.post(new Runnable() {
                                            @Override public void run() {
                                                if (gpuHomeVisible) {
                                                    showHome();
                                                } else {
                                                    updateGpuCard();
                                                }
                                            }
                                        });
                                        refreshGpu(false);
                                    } catch (Exception e) {
                                        toast("Não consegui desligar: "
                                                + cleanDetail(
                                                        e.getMessage()));
                                        refreshGpu(false);
                                    } finally {
                                        clearGpuBusy();
                                    }
                                }
                            });
                        }
                    });
        } else {
            confirm("Ligar a GPU?",
                    "Vai começar a cobrar ~US$ 0,34/h (RTX 4090 Community) "
                            + "até você desligar. Se a 4090 estiver sem GPU "
                            + "livre, liga uma reserva mais avançada "
                            + "(RTX 5090, até US$ 0,69/h) e o app mostra "
                            + "qual ligou. O botão DESLIGAR fica sempre "
                            + "visível.",
                    new Runnable() {
                        @Override public void run() {
                            startGpu();
                        }
                    });
        }
    }

    /** Ligar: abre o auxiliar na hora e acompanha até ficar pronta. */
    private void startGpu() {
        gpuStartingLocal = true;
        gpuWasStarting = true;
        gpuLastStep = 0;
        gpuConnError = "";
        // Status otimista p/ o painel abrir já na etapa 1, sem esperar
        // a resposta do servidor (que pode demorar criando o Pod).
        try {
            JSONObject optimistic = new JSONObject();
            optimistic.put("state", "starting");
            optimistic.put("stage", "creating");
            optimistic.put("stage_label", "Criando o Pod…");
            optimistic.put("detail",
                    "Enviando o pedido para ligar a GPU…");
            optimistic.put("session_seconds", 0);
            optimistic.put("session_cost_usd", 0);
            if (gpuStatus != null) {
                if (!gpuStatus.isNull("balance_usd")) {
                    optimistic.put("balance_usd",
                            gpuStatus.optDouble("balance_usd"));
                }
                optimistic.put("price_usd_hour",
                        gpuStatus.optDouble("price_usd_hour", 0.34));
            }
            gpuStatus = optimistic;
            gpuStatusAtMs = System.currentTimeMillis();
        } catch (Exception ignored) { }
        updateGpuCard();
        setGpuBtnBusy("Ligando… (enviando o pedido)");
        runAsync(new Runnable() {
            @Override public void run() {
                try {
                    JSONObject r = gpuActionResilient("/api/gpu/start");
                    applyGpuStatus(r);
                    gpuLastRefreshMs = System.currentTimeMillis();
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                    if ("ready".equals(r.optString("state")) && !onPod
                            && !r.isNull("pod_url")) {
                        gpuWasStarting = false;
                        connectToPod(true);
                    } else {
                        refreshGpu(false);
                    }
                } catch (Exception e) {
                    // Erro claro em português no cartão (nunca JSON cru),
                    // com o botão "Tentar de novo" logo abaixo.
                    gpuStartingLocal = false;
                    gpuWasStarting = false;
                    try {
                        JSONObject err = new JSONObject();
                        err.put("state", "error");
                        err.put("stage", "error");
                        err.put("stage_label",
                                "Não consegui ligar a GPU");
                        err.put("detail", cleanDetail(e.getMessage()));
                        gpuStatus = err;
                        gpuStatusAtMs = System.currentTimeMillis();
                    } catch (Exception ignored) { }
                    ui.post(new Runnable() {
                        @Override public void run() { updateGpuCard(); }
                    });
                } finally {
                    clearGpuBusy();
                }
            }
        });
    }

    private void showGpuKeyDialog() {
        final EditText keyIn = new EditText(this);
        keyIn.setHint("Cole a chave (Settings → API Keys no RunPod)");
        new AlertDialog.Builder(this)
                .setTitle("Chave da API do RunPod")
                .setMessage("Ela fica salva só no servidor (mascarada), "
                        + "nunca no chat nem no app.")
                .setView(keyIn)
                .setPositiveButton("Salvar chave",
                        new DialogInterface.OnClickListener() {
                            @Override public void onClick(DialogInterface d, int w) {
                                final String key = keyIn.getText().toString().trim();
                                async(new AsyncTask() {
                                    @Override public void run() throws Exception {
                                        JSONObject body = new JSONObject();
                                        body.put("api_key", key);
                                        JSONObject r = controller.post(
                                                "/api/gpu/api-key", body);
                                        toast(r.optString("detail", "Chave salva"));
                                        refreshGpu(true);
                                    }
                                });
                            }
                        })
                .setNegativeButton("Cancelar", null)
                .show();
    }

    private void confirm(String title, String msg, final Runnable yes) {
        new AlertDialog.Builder(this)
                .setTitle(title).setMessage(msg)
                .setPositiveButton("Sim", new DialogInterface.OnClickListener() {
                    @Override public void onClick(DialogInterface d, int w) {
                        yes.run();
                    }
                })
                .setNegativeButton("Não", null)
                .show();
    }

    // --------------------------------------------------------- nova produção
    private String projectId;
    private JSONArray subtitlePresets = new JSONArray();

    private void ensureProject() throws Exception {
        if (projectId != null) return;
        JSONArray projects = api.getArr("/api/projects");
        if (projects.length() > 0) {
            projectId = projects.getJSONObject(0).getString("id");
            return;
        }
        JSONObject body = new JSONObject();
        body.put("title", "App Android");
        body.put("idea", "Produções criadas pelo app");
        body.put("style", "cinematografico");
        body.put("aspect", "9:16");
        projectId = api.post("/api/projects", body).getString("id");
    }

    private void showCreate() {
        final LinearLayout root = screen("Nova produção"
                + (onPod ? " 🟢 GPU" : ""));
        label(root, "Título");
        final EditText titleIn = input(root, "Ex.: O sinal que nunca respondeu", "");
        label(root, "Ideia");
        final EditText ideaIn = input(root, "Descreva a ideia do vídeo…", "");
        ideaIn.setMinLines(3);
        label(root, "Roteiro (opcional — vazio = agentes escrevem)");
        final EditText scriptIn = input(root, "Cole um roteiro pronto…", "");
        scriptIn.setMinLines(2);
        label(root, "Estilo");
        final Spinner styleSp = spinner(root, new String[]{
                "cinematografico", "documentario", "serie", "meme"});
        label(root, "Formato");
        final Spinner aspectSp = spinner(root, new String[]{"9:16", "16:9", "1:1"});
        label(root, "Duração");
        final String[] durLabels = {"30 segundos (teste)", "1 minuto (teste)",
                "5 minutos", "10 minutos", "30 minutos"};
        final double[] durMinutes = {0.5, 1, 5, 10, 30};
        final Spinner durSp = spinner(root, durLabels);
        durSp.setSelection(1);
        label(root, "Qualidade (preset GPU)");
        final Spinner presetSp = spinner(root, new String[]{
                "rascunho", "profissional", "cinema"});
        presetSp.setSelection(1);
        label(root, "Motor");
        final Spinner engineSp = spinner(root, new String[]{
                "auto", "local_preview", "comfyui_wan"});
        label(root, "Legenda animada");
        final Spinner subSp = spinner(root, new String[]{"karaoke"});
        label(root, "Título de abertura (texto na tela)");
        final EditText openIn = input(root, "Opcional", "");
        label(root, "CTA final (texto na tela)");
        final EditText ctaIn = input(root, "Ex.: Siga para a parte 2", "");
        label(root, "Personagem (opcional): nome + aparência");
        final EditText charNameIn = input(root, "Nome (ex.: Caio)", "");
        final EditText charLookIn = input(root,
                "Aparência/figurino (ex.: moletom bordô, colar de crânio)", "");
        final TextView estimateText = text(root, "", 14, MUTED);

        async(new AsyncTask() {
            @Override public void run() throws Exception {
                JSONObject cat = api.getObj("/api/subtitle-presets");
                subtitlePresets = cat.optJSONArray("presets");
                if (subtitlePresets == null) subtitlePresets = new JSONArray();
                final String[] labels = new String[subtitlePresets.length()];
                for (int i = 0; i < subtitlePresets.length(); i++) {
                    labels[i] = subtitlePresets.getJSONObject(i)
                            .optString("label", "preset");
                }
                ui.post(new Runnable() {
                    @Override public void run() {
                        ArrayAdapter<String> a = new ArrayAdapter<String>(
                                StudioActivity.this,
                                android.R.layout.simple_spinner_item, labels);
                        a.setDropDownViewResource(
                                android.R.layout.simple_spinner_dropdown_item);
                        subSp.setAdapter(a);
                    }
                });
            }
        });

        button(root, "💰 Estimar custo/tempo na GPU", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        async(new AsyncTask() {
                            @Override public void run() throws Exception {
                                JSONObject body = new JSONObject();
                                body.put("duration_minutes",
                                        durMinutes[durSp.getSelectedItemPosition()]);
                                body.put("preset",
                                        presetSp.getSelectedItem().toString());
                                body.put("gpu", "rtx4090_community");
                                JSONObject e = api.post("/api/estimate", body);
                                final String msg = String.format(Locale.US,
                                        "%d cenas · ~%.0f min de parede · "
                                                + "estimativa US$ %.2f "
                                                + "(US$ %.2f/h)\n%s",
                                        e.optInt("scenes"),
                                        e.optDouble("wall_minutes"),
                                        e.optDouble("estimated_usd"),
                                        e.optDouble("usd_per_hour"),
                                        e.optString("note"));
                                ui.post(new Runnable() {
                                    @Override public void run() {
                                        estimateText.setText(msg);
                                    }
                                });
                            }
                        });
                    }
                });

        button(root, "🎬 Criar e gerar", ACCENT, new View.OnClickListener() {
            @Override public void onClick(View v) {
                final String title = titleIn.getText().toString().trim();
                final String idea = ideaIn.getText().toString().trim();
                if (title.isEmpty() || idea.isEmpty()) {
                    toast("Preencha título e ideia.");
                    return;
                }
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        ensureProject();
                        String charName = charNameIn.getText().toString().trim();
                        if (!charName.isEmpty()) {
                            JSONObject c = new JSONObject();
                            c.put("name", charName);
                            c.put("appearance",
                                    charLookIn.getText().toString().trim());
                            api.post("/api/projects/" + projectId
                                    + "/characters", c);
                        }
                        JSONObject body = new JSONObject();
                        body.put("title", title);
                        body.put("idea", idea);
                        body.put("script", scriptIn.getText().toString());
                        body.put("style", styleSp.getSelectedItem().toString());
                        body.put("aspect", aspectSp.getSelectedItem().toString());
                        body.put("duration_minutes",
                                durMinutes[durSp.getSelectedItemPosition()]);
                        body.put("preset", presetSp.getSelectedItem().toString());
                        body.put("engine", engineSp.getSelectedItem().toString());
                        body.put("gpu", "rtx4090_community");
                        int subIdx = subSp.getSelectedItemPosition();
                        if (subIdx >= 0 && subIdx < subtitlePresets.length()) {
                            JSONObject st = new JSONObject();
                            st.put("preset", subtitlePresets
                                    .getJSONObject(subIdx).optString("id"));
                            body.put("subtitle_style", st);
                        }
                        body.put("opening_title", openIn.getText().toString());
                        body.put("final_cta", ctaIn.getText().toString());
                        JSONObject prod = api.post("/api/projects/" + projectId
                                + "/productions", body);
                        final String pid = prod.getString("id");
                        toast("Produção criada! Gerando…");
                        ui.post(new Runnable() {
                            @Override public void run() { showProduction(pid); }
                        });
                    }
                });
            }
        });
        button(root, "Voltar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showHome(); }
        });
    }

    // ------------------------------------------------------------ produções
    private void showProductions() {
        final LinearLayout root = screen("Minhas produções"
                + (onPod ? " 🟢 GPU" : ""));
        final TextView status = text(root, "Carregando…", 14, MUTED);
        final LinearLayout list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        root.addView(list);
        button(root, "Atualizar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showProductions(); }
        });
        button(root, "Voltar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showHome(); }
        });
        async(new AsyncTask() {
            @Override public void run() throws Exception {
                final JSONArray prods = api.getArr("/api/productions");
                ui.post(new Runnable() {
                    @Override public void run() {
                        status.setText(prods.length() + " produção(ões) neste servidor"
                                + (onPod ? " (Pod GPU)" : " (controlador)"));
                        for (int i = 0; i < prods.length(); i++) {
                            JSONObject p = prods.optJSONObject(i);
                            if (p == null) continue;
                            final String pid = p.optString("id");
                            String line = p.optString("title", "Sem título")
                                    + "\n" + p.optString("status") + " · "
                                    + p.optInt("progress") + "% · "
                                    + p.optString("stage")
                                    + (onPod ? " · 🟢 GPU" : "");
                            button(list, line, CARD, new View.OnClickListener() {
                                @Override public void onClick(View v) {
                                    showProduction(pid);
                                }
                            });
                        }
                    }
                });
            }
        });
    }

    private void showProduction(final String pid) {
        currentProductionId = pid;
        final LinearLayout root = screen("Produção" + (onPod ? " 🟢 GPU" : ""));
        final TextView pctText = text(root, "…%", 34, Color.WHITE);
        pctText.setGravity(Gravity.CENTER);
        final ProgressBar bar = new ProgressBar(this, null,
                android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        root.addView(bar);
        final TextView stageText = text(root, "Carregando…", 15, MUTED);
        stageText.setGravity(Gravity.CENTER);
        final VideoView player = new VideoView(this);
        LinearLayout.LayoutParams vvLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(380));
        vvLp.topMargin = dp(12);
        player.setLayoutParams(vvLp);
        player.setVisibility(View.GONE);
        MediaController mc = new MediaController(this);
        mc.setAnchorView(player);
        player.setMediaController(mc);
        root.addView(player);

        final LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        root.addView(actions);
        label(root, "Cenas (toque para regenerar/substituir)");
        final LinearLayout scenesBox = new LinearLayout(this);
        scenesBox.setOrientation(LinearLayout.VERTICAL);
        root.addView(scenesBox);
        label(root, "Diário dos agentes");
        final TextView diary = text(root, "", 13, MUTED);
        button(root, "Voltar às produções", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showProductions(); }
        });
        button(root, "🏠 Início (GPU)", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showHome(); }
        });

        final boolean[] actionsBuilt = {false};
        final Runnable refresh = new Runnable() {
            @Override public void run() {
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        final JSONObject p = api.getObj("/api/productions/" + pid);
                        ui.post(new Runnable() {
                            @Override public void run() {
                                int pct = p.optInt("progress");
                                pctText.setText(pct + "%");
                                bar.setProgress(pct);
                                stageText.setText(p.optString("title") + "\n"
                                        + p.optString("status") + " · "
                                        + p.optString("stage")
                                        + (p.isNull("error") ? ""
                                                : "\n⚠️ " + p.optString("error")));
                                // diário
                                JSONArray events = p.optJSONArray("events");
                                StringBuilder sb = new StringBuilder();
                                if (events != null) {
                                    for (int i = Math.max(0, events.length() - 25);
                                         i < events.length(); i++) {
                                        JSONObject e = events.optJSONObject(i);
                                        if (e != null) sb.append("• ")
                                                .append(e.optString("agent"))
                                                .append(": ")
                                                .append(e.optString("message"))
                                                .append("\n");
                                    }
                                }
                                diary.setText(sb.toString());
                                // cenas
                                scenesBox.removeAllViews();
                                JSONArray scenes = p.optJSONArray("scenes");
                                if (scenes != null) {
                                    for (int i = 0; i < scenes.length(); i++) {
                                        JSONObject s = scenes.optJSONObject(i);
                                        if (s == null) continue;
                                        addSceneRow(scenesBox, pid, s);
                                    }
                                }
                                boolean done = "done".equals(p.optString("status"));
                                if (done && !actionsBuilt[0]) {
                                    actionsBuilt[0] = true;
                                    buildProductionActions(actions, pid, player,
                                            pctText, bar, stageText);
                                }
                                if (done || "failed".equals(p.optString("status"))) {
                                    stopPolling();
                                    if ("failed".equals(p.optString("status"))) {
                                        button(actions, "↻ Tentar de novo", ACCENT,
                                                new View.OnClickListener() {
                                                    @Override public void onClick(View v) {
                                                        async(new AsyncTask() {
                                                            @Override public void run() throws Exception {
                                                                api.post("/api/productions/" + pid + "/retry", null);
                                                                ui.post(new Runnable() {
                                                                    @Override public void run() { showProduction(pid); }
                                                                });
                                                            }
                                                        });
                                                    }
                                                });
                                    }
                                }
                            }
                        });
                    }
                });
            }
        };
        refresh.run();
        pollEvery(3000, refresh);
    }

    private void addSceneRow(LinearLayout box, final String pid,
                             final JSONObject s) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(0, dp(6), 0, dp(6));
        final ImageView thumb = new ImageView(this);
        thumb.setLayoutParams(new LinearLayout.LayoutParams(dp(72), dp(96)));
        thumb.setScaleType(ImageView.ScaleType.CENTER_CROP);
        thumb.setBackgroundColor(CARD);
        row.addView(thumb);
        TextView tv = new TextView(this);
        tv.setText("Cena " + (s.optInt("idx") + 1) + ": "
                + s.optString("title") + "\n" + s.optString("status") + " · "
                + String.format(Locale.US, "%.0fs", s.optDouble("duration_seconds"))
                + "\n" + s.optString("narration"));
        tv.setTextColor(Color.WHITE);
        tv.setTextSize(13);
        tv.setPadding(dp(10), 0, 0, 0);
        row.addView(tv);
        final String sceneId = s.optString("id");
        row.setOnClickListener(new View.OnClickListener() {
            @Override public void onClick(View v) {
                new AlertDialog.Builder(StudioActivity.this)
                        .setTitle("Cena " + (s.optInt("idx") + 1))
                        .setItems(new String[]{
                                        "Substituir por vídeo de banco (editor)",
                                        "Regenerar cena"},
                                new DialogInterface.OnClickListener() {
                                    @Override public void onClick(DialogInterface d, int w) {
                                        if (w == 0) {
                                            showEditor(pid, sceneId);
                                        } else {
                                            async(new AsyncTask() {
                                                @Override public void run() throws Exception {
                                                    api.post("/api/productions/" + pid
                                                            + "/scenes/" + sceneId
                                                            + "/regenerate", null);
                                                    toast("Regenerando cena…");
                                                    ui.post(new Runnable() {
                                                        @Override public void run() { showProduction(pid); }
                                                    });
                                                }
                                            });
                                        }
                                    }
                                })
                        .show();
            }
        });
        box.addView(row);
        final String kf = s.optString("keyframe_url", "");
        if (!kf.isEmpty() && !"null".equals(kf)) {
            runAsync(new Runnable() {
                @Override public void run() {
                    final Bitmap bmp = api.image(kf);
                    if (bmp != null) ui.post(new Runnable() {
                        @Override public void run() { thumb.setImageBitmap(bmp); }
                    });
                }
            });
        }
    }

    private void buildProductionActions(LinearLayout actions, final String pid,
                                        final VideoView player,
                                        final TextView pctText,
                                        final ProgressBar bar,
                                        final TextView stageText) {
        button(actions, "▶ Baixar e assistir", ACCENT, new View.OnClickListener() {
            @Override public void onClick(View v) {
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        File dir = new File(getExternalFilesDir(null), "videos");
                        if (!dir.exists()) dir.mkdirs();
                        File dest = new File(dir, "beyond-" + pid + ".mp4");
                        api.download("/api/productions/" + pid + "/video", dest,
                                new ApiClient.Progress() {
                                    @Override public void onPct(final int pct) {
                                        ui.post(new Runnable() {
                                            @Override public void run() {
                                                pctText.setText(pct + "%");
                                                bar.setProgress(pct);
                                                stageText.setText("Baixando vídeo… faltam "
                                                        + (100 - pct) + "%");
                                            }
                                        });
                                    }
                                });
                        downloadedVideo = dest;
                        ui.post(new Runnable() {
                            @Override public void run() {
                                pctText.setText("100%");
                                stageText.setText("Vídeo pronto 🎉");
                                player.setVisibility(View.VISIBLE);
                                player.setVideoPath(dest.getAbsolutePath());
                                player.start();
                            }
                        });
                    }
                });
            }
        });
        button(actions, "Salvar na galeria", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { saveDownloadedToGallery(); }
        });
        button(actions, "Compartilhar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { shareDownloaded(); }
        });
        button(actions, "✂️ Editor de timeline (trocar cena)", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { showEditor(pid, null); }
                });
        button(actions, "🎨 Legendas animadas e textos", CARD,
                new View.OnClickListener() {
                    @Override public void onClick(View v) { showSubtitles(pid); }
                });
    }

    private void saveDownloadedToGallery() {
        if (downloadedVideo == null || !downloadedVideo.exists()) {
            toast("Baixe o vídeo primeiro (Baixar e assistir).");
            return;
        }
        final File src = downloadedVideo;
        runAsync(new Runnable() {
            @Override public void run() {
                try {
                    ContentValues values = new ContentValues();
                    values.put(MediaStore.Video.Media.DISPLAY_NAME, src.getName());
                    values.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
                    values.put(MediaStore.Video.Media.RELATIVE_PATH,
                            Environment.DIRECTORY_MOVIES + "/BeyondStudioAI");
                    values.put(MediaStore.Video.Media.IS_PENDING, 1);
                    Uri uri = getContentResolver().insert(
                            MediaStore.Video.Media.EXTERNAL_CONTENT_URI, values);
                    if (uri == null) throw new Exception("MediaStore recusou");
                    OutputStream os = getContentResolver().openOutputStream(uri);
                    FileInputStream in = new FileInputStream(src);
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) > 0) os.write(buf, 0, n);
                    in.close();
                    os.close();
                    values.clear();
                    values.put(MediaStore.Video.Media.IS_PENDING, 0);
                    getContentResolver().update(uri, values, null, null);
                    toast("Salvo na galeria (Movies/BeyondStudioAI) ✅");
                } catch (Exception e) {
                    toast("Erro ao salvar: " + e.getMessage());
                }
            }
        });
    }

    private void shareDownloaded() {
        if (downloadedVideo == null || !downloadedVideo.exists()) {
            toast("Baixe o vídeo primeiro (Baixar e assistir).");
            return;
        }
        Uri uri = Uri.parse("content://com.beyond.studio.fileprovider/"
                + downloadedVideo.getName());
        Intent intent = new Intent(Intent.ACTION_SEND);
        intent.setType("video/mp4");
        intent.putExtra(Intent.EXTRA_STREAM, uri);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        startActivity(Intent.createChooser(intent, "Compartilhar vídeo"));
    }

    // --------------------------------------------------------------- editor
    private void showEditor(final String pid, final String preselectScene) {
        final LinearLayout root = screen("Editor de timeline");
        text(root, "Toque numa cena, busque um vídeo nos bancos livres, "
                + "defina o recorte e substitua. Dá para desfazer.", 14, MUTED);
        label(root, "Cenas");
        HorizontalScrollView hscroll = new HorizontalScrollView(this);
        final LinearLayout timeline = new LinearLayout(this);
        timeline.setOrientation(LinearLayout.HORIZONTAL);
        hscroll.addView(timeline);
        root.addView(hscroll);
        final TextView selectedText = text(root, "Nenhuma cena selecionada",
                15, Color.WHITE);
        final String[] selectedScene = {preselectScene};
        final boolean[] canRestore = {false};

        label(root, "Buscar vídeo nos bancos (Pixabay, NASA, Wikimedia…)");
        final EditText queryIn = input(root, "Ex.: ocean waves", "ocean waves");
        final LinearLayout results = new LinearLayout(this);
        results.setOrientation(LinearLayout.VERTICAL);
        final JSONObject[] selectedVideo = {null};
        final TextView videoText = text(root, "", 14, MUTED);

        label(root, "Recorte: início (segundos)");
        final SeekBar inBar = new SeekBar(this);
        inBar.setMax(60);
        root.addView(inBar);
        final TextView inText = text(root, "começa em 0s", 14, MUTED);
        label(root, "Recorte: duração da cena (segundos)");
        final SeekBar durBar = new SeekBar(this);
        durBar.setMax(9);
        durBar.setProgress(4); // 5s
        root.addView(durBar);
        final TextView durText = text(root, "duração 5s", 14, MUTED);
        inBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int p, boolean u) {
                inText.setText("começa em " + p + "s");
            }
            @Override public void onStartTrackingTouch(SeekBar s) { }
            @Override public void onStopTrackingTouch(SeekBar s) { }
        });
        durBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int p, boolean u) {
                durText.setText("duração " + (p + 1) + "s");
            }
            @Override public void onStartTrackingTouch(SeekBar s) { }
            @Override public void onStopTrackingTouch(SeekBar s) { }
        });

        button(root, "🔎 Buscar vídeos", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) {
                final String q = queryIn.getText().toString().trim();
                videoText.setText("Buscando em todos os bancos…");
                async(new AsyncTask() {
                    @Override public void run() throws Exception {
                        JSONObject r = api.getObj("/api/editor/stock-videos?q="
                                + enc(q) + "&limit=16");
                        final JSONArray items = r.optJSONArray("results");
                        ui.post(new Runnable() {
                            @Override public void run() {
                                results.removeAllViews();
                                videoText.setText(items == null ? "Sem resultados"
                                        : items.length() + " vídeos — toque para escolher");
                                if (items == null) return;
                                for (int i = 0; i < items.length(); i++) {
                                    JSONObject it = items.optJSONObject(i);
                                    if (it != null) addStockRow(results, it,
                                            new StockPick() {
                                                @Override public void pick(JSONObject item) {
                                                    selectedVideo[0] = item;
                                                    videoText.setText("Escolhido: "
                                                            + item.optString("title")
                                                            + " (" + item.optString("source")
                                                            + ", " + item.optString("license") + ")");
                                                }
                                            });
                                }
                            }
                        });
                    }
                });
            }
        });
        root.addView(results);

        button(root, "✅ Pronto para substituir", ACCENT,
                new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        if (selectedScene[0] == null) {
                            toast("Selecione uma cena na timeline.");
                            return;
                        }
                        if (selectedVideo[0] == null) {
                            toast("Busque e escolha um vídeo de banco.");
                            return;
                        }
                        final JSONObject item = selectedVideo[0];
                        final int inPoint = inBar.getProgress();
                        final int duration = durBar.getProgress() + 1;
                        confirm("Substituir a cena?",
                                "Vídeo: " + item.optString("title")
                                        + "\nRecorte: " + inPoint + "s → "
                                        + (inPoint + duration) + "s ("
                                        + duration + "s de cena)\n"
                                        + "Narração/trilha/legendas são mantidas "
                                        + "e reajustadas.",
                                new Runnable() {
                                    @Override public void run() {
                                        async(new AsyncTask() {
                                            @Override public void run() throws Exception {
                                                JSONObject body = new JSONObject();
                                                body.put("video_url", item.optString("url"));
                                                body.put("in_point", inPoint);
                                                body.put("duration", duration);
                                                body.put("title", item.optString("title"));
                                                body.put("creator", item.optString("creator"));
                                                body.put("license", item.optString("license"));
                                                body.put("source", item.optString("source"));
                                                body.put("page", item.optString("page"));
                                                api.post("/api/productions/" + pid
                                                        + "/scenes/" + selectedScene[0]
                                                        + "/replace", body);
                                                toast("Substituindo cena e re-renderizando…");
                                                ui.post(new Runnable() {
                                                    @Override public void run() { showProduction(pid); }
                                                });
                                            }
                                        });
                                    }
                                });
                    }
                });
        final Button restoreBtn = button(root, "↩ Desfazer (voltar cena original)",
                CARD, new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        if (selectedScene[0] == null || !canRestore[0]) {
                            toast("Esta cena não tem original para restaurar.");
                            return;
                        }
                        async(new AsyncTask() {
                            @Override public void run() throws Exception {
                                api.post("/api/productions/" + pid + "/scenes/"
                                        + selectedScene[0] + "/restore", null);
                                toast("Restaurando cena original…");
                                ui.post(new Runnable() {
                                    @Override public void run() { showProduction(pid); }
                                });
                            }
                        });
                    }
                });
        button(root, "Voltar à produção", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showProduction(pid); }
        });

        async(new AsyncTask() {
            @Override public void run() throws Exception {
                JSONObject tl = api.getObj("/api/productions/" + pid + "/timeline");
                final JSONArray scenes = tl.optJSONArray("scenes");
                ui.post(new Runnable() {
                    @Override public void run() {
                        if (scenes == null) return;
                        for (int i = 0; i < scenes.length(); i++) {
                            final JSONObject s = scenes.optJSONObject(i);
                            if (s == null) continue;
                            LinearLayout cell = new LinearLayout(StudioActivity.this);
                            cell.setOrientation(LinearLayout.VERTICAL);
                            cell.setPadding(dp(4), dp(4), dp(4), dp(4));
                            final ImageView thumb = new ImageView(StudioActivity.this);
                            thumb.setLayoutParams(new LinearLayout.LayoutParams(
                                    dp(90), dp(120)));
                            thumb.setScaleType(ImageView.ScaleType.CENTER_CROP);
                            thumb.setBackgroundColor(CARD);
                            cell.addView(thumb);
                            TextView tv = new TextView(StudioActivity.this);
                            tv.setText((s.optInt("idx") + 1) + " · "
                                    + String.format(Locale.US, "%.0fs",
                                            s.optDouble("duration"))
                                    + ("stock_video".equals(s.optString("origin"))
                                            ? " · banco" : ""));
                            tv.setTextColor(Color.WHITE);
                            tv.setTextSize(12);
                            tv.setGravity(Gravity.CENTER);
                            cell.addView(tv);
                            cell.setOnClickListener(new View.OnClickListener() {
                                @Override public void onClick(View v) {
                                    selectedScene[0] = s.optString("scene_id");
                                    canRestore[0] = s.optBoolean("can_restore");
                                    selectedText.setText("Cena "
                                            + (s.optInt("idx") + 1) + ": "
                                            + s.optString("title") + " ("
                                            + String.format(Locale.US, "%.1f–%.1fs",
                                                    s.optDouble("start"),
                                                    s.optDouble("end")) + ")"
                                            + (canRestore[0]
                                                    ? " · tem original p/ desfazer" : ""));
                                }
                            });
                            if (s.optString("scene_id").equals(preselectScene)) {
                                cell.performClick();
                            }
                            timeline.addView(cell);
                            final String kf = s.optString("keyframe_url", "");
                            if (!kf.isEmpty() && !"null".equals(kf)) {
                                runAsync(new Runnable() {
                                    @Override public void run() {
                                        final Bitmap bmp = api.image(kf);
                                        if (bmp != null) ui.post(new Runnable() {
                                            @Override public void run() {
                                                thumb.setImageBitmap(bmp);
                                            }
                                        });
                                    }
                                });
                            }
                        }
                    }
                });
            }
        });
    }

    private interface StockPick { void pick(JSONObject item); }

    private void addStockRow(LinearLayout box, final JSONObject item,
                             final StockPick pick) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setPadding(0, dp(6), 0, dp(6));
        final ImageView thumb = new ImageView(this);
        thumb.setLayoutParams(new LinearLayout.LayoutParams(dp(96), dp(64)));
        thumb.setScaleType(ImageView.ScaleType.CENTER_CROP);
        thumb.setBackgroundColor(CARD);
        row.addView(thumb);
        TextView tv = new TextView(this);
        String dur = item.isNull("duration") ? ""
                : String.format(Locale.US, " · %.0fs", item.optDouble("duration"));
        tv.setText(item.optString("title") + "\n" + item.optString("source")
                + " · " + item.optString("license") + dur
                + (item.optString("creator").isEmpty() ? ""
                        : "\npor " + item.optString("creator")));
        tv.setTextColor(Color.WHITE);
        tv.setTextSize(13);
        tv.setPadding(dp(10), 0, 0, 0);
        row.addView(tv);
        if (pick != null) {
            row.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { pick.pick(item); }
            });
        }
        box.addView(row);
        final String thumbUrl = item.optString("thumb", "");
        if (!thumbUrl.isEmpty()) {
            runAsync(new Runnable() {
                @Override public void run() {
                    final Bitmap bmp = api.image(thumbUrl);
                    if (bmp != null) ui.post(new Runnable() {
                        @Override public void run() { thumb.setImageBitmap(bmp); }
                    });
                }
            });
        }
    }

    // --------------------------------------------------- legendas e textos
    private void showSubtitles(final String pid) {
        final LinearLayout root = screen("Legendas animadas e textos");
        final TextView status = text(root, "Carregando estilos…", 14, MUTED);
        label(root, "Modelo de legenda");
        final Spinner presetSp = spinner(root, new String[]{"karaoke"});
        label(root, "Fonte");
        final Spinner fontSp = spinner(root, new String[]{"Montserrat"});
        label(root, "Tamanho");
        final SeekBar sizeBar = new SeekBar(this);
        sizeBar.setMax(86);
        sizeBar.setProgress(30);
        root.addView(sizeBar);
        final TextView sizeText = text(root, "54px", 14, MUTED);
        sizeBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar s, int p, boolean u) {
                sizeText.setText((p + 24) + "px");
            }
            @Override public void onStartTrackingTouch(SeekBar s) { }
            @Override public void onStopTrackingTouch(SeekBar s) { }
        });
        label(root, "Cor do texto / destaque / contorno (#RRGGBB)");
        final EditText colorIn = input(root, "#FFFFFF", "#FFFFFF");
        final EditText highlightIn = input(root, "#FFD23C", "#FFD23C");
        final EditText outlineColorIn = input(root, "#000000", "#000000");
        label(root, "Posição");
        final Spinner posSp = spinner(root, new String[]{"bottom", "center", "top"});
        label(root, "Título de abertura / CTA final");
        final EditText openIn = input(root, "Título de abertura", "");
        final EditText ctaIn = input(root, "CTA final", "");
        label(root, "Textos livres na tela (um por linha: texto;início;fim;posição)");
        final EditText textsIn = input(root,
                "Caio, 23 — Áries;2;6;top", "");
        textsIn.setMinLines(3);

        final JSONArray[] presets = {new JSONArray()};
        async(new AsyncTask() {
            @Override public void run() throws Exception {
                JSONObject cat = api.getObj("/api/subtitle-presets");
                presets[0] = cat.optJSONArray("presets");
                final JSONArray fonts = cat.optJSONArray("fonts");
                JSONObject current = api.getObj("/api/productions/" + pid
                        + "/subtitle-style");
                final JSONObject style = current.optJSONObject("style");
                final JSONArray screenTexts = current.optJSONArray("screen_texts");
                final String opening = current.optString("opening_title");
                final String cta = current.optString("final_cta");
                ui.post(new Runnable() {
                    @Override public void run() {
                        if (presets[0] != null) {
                            String[] labels = new String[presets[0].length()];
                            for (int i = 0; i < labels.length; i++) {
                                labels[i] = presets[0].optJSONObject(i)
                                        .optString("label");
                            }
                            ArrayAdapter<String> a = new ArrayAdapter<String>(
                                    StudioActivity.this,
                                    android.R.layout.simple_spinner_item, labels);
                            a.setDropDownViewResource(
                                    android.R.layout.simple_spinner_dropdown_item);
                            presetSp.setAdapter(a);
                        }
                        if (fonts != null) {
                            String[] fl = new String[fonts.length()];
                            for (int i = 0; i < fl.length; i++) {
                                fl[i] = fonts.optString(i);
                            }
                            ArrayAdapter<String> a = new ArrayAdapter<String>(
                                    StudioActivity.this,
                                    android.R.layout.simple_spinner_item, fl);
                            a.setDropDownViewResource(
                                    android.R.layout.simple_spinner_dropdown_item);
                            fontSp.setAdapter(a);
                        }
                        if (style != null) {
                            sizeBar.setProgress(
                                    Math.max(0, style.optInt("size", 54) - 24));
                            colorIn.setText(style.optString("color", "#FFFFFF"));
                            highlightIn.setText(
                                    style.optString("highlight", "#FFD23C"));
                            outlineColorIn.setText(
                                    style.optString("outline_color", "#000000"));
                        }
                        openIn.setText(opening);
                        ctaIn.setText(cta);
                        if (screenTexts != null) {
                            StringBuilder sb = new StringBuilder();
                            for (int i = 0; i < screenTexts.length(); i++) {
                                JSONObject t = screenTexts.optJSONObject(i);
                                if (t == null) continue;
                                sb.append(t.optString("text")).append(";")
                                        .append(t.optDouble("start")).append(";")
                                        .append(t.optDouble("end")).append(";")
                                        .append(t.optString("position", "top"))
                                        .append("\n");
                            }
                            textsIn.setText(sb.toString().trim());
                        }
                        status.setText("Edite e toque em Aplicar — re-renderiza "
                                + "só a legenda, sem regenerar cenas.");
                    }
                });
            }
        });

        button(root, "🎨 Aplicar (re-renderizar legenda)", ACCENT,
                new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        async(new AsyncTask() {
                            @Override public void run() throws Exception {
                                JSONObject style = new JSONObject();
                                int idx = presetSp.getSelectedItemPosition();
                                if (presets[0] != null && idx >= 0
                                        && idx < presets[0].length()) {
                                    style.put("preset", presets[0]
                                            .getJSONObject(idx).optString("id"));
                                }
                                if (fontSp.getSelectedItem() != null) {
                                    style.put("font",
                                            fontSp.getSelectedItem().toString());
                                }
                                style.put("size", sizeBar.getProgress() + 24);
                                style.put("color", colorIn.getText().toString().trim());
                                style.put("highlight",
                                        highlightIn.getText().toString().trim());
                                style.put("outline_color",
                                        outlineColorIn.getText().toString().trim());
                                style.put("position",
                                        posSp.getSelectedItem().toString());
                                style.put("animation", true);
                                JSONArray texts = new JSONArray();
                                for (String line : textsIn.getText().toString()
                                        .split("\n")) {
                                    String[] parts = line.split(";");
                                    if (parts.length < 3
                                            || parts[0].trim().isEmpty()) continue;
                                    JSONObject t = new JSONObject();
                                    t.put("text", parts[0].trim());
                                    t.put("start", Double.parseDouble(parts[1].trim()));
                                    t.put("end", Double.parseDouble(parts[2].trim()));
                                    t.put("position", parts.length > 3
                                            ? parts[3].trim() : "top");
                                    texts.put(t);
                                }
                                JSONObject body = new JSONObject();
                                body.put("style", style);
                                body.put("screen_texts", texts);
                                body.put("opening_title",
                                        openIn.getText().toString());
                                body.put("final_cta", ctaIn.getText().toString());
                                body.put("apply", true);
                                JSONObject r = api.put("/api/productions/" + pid
                                        + "/subtitle-style", body);
                                toast("Legenda salva: " + r.optString("status"));
                                ui.post(new Runnable() {
                                    @Override public void run() { showProduction(pid); }
                                });
                            }
                        });
                    }
                });
        button(root, "Voltar à produção", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showProduction(pid); }
        });
    }

    // ---------------------------------------------------------------- bancos
    private void showBanks(String unused1, String unused2) {
        final LinearLayout root = screen("Bancos livres");
        text(root, "Vídeo e imagem de Pixabay, NASA, Wikimedia, Internet "
                + "Archive e Openverse — com licença de cada item.", 14, MUTED);
        label(root, "Tipo");
        final Spinner typeSp = spinner(root, new String[]{"video", "image"});
        label(root, "Busca");
        final EditText queryIn = input(root, "Ex.: space nebula", "space nebula");
        final TextView status = text(root, "", 14, MUTED);
        final LinearLayout results = new LinearLayout(this);
        results.setOrientation(LinearLayout.VERTICAL);
        button(root, "🔎 Buscar em todos os bancos", ACCENT,
                new View.OnClickListener() {
                    @Override public void onClick(View v) {
                        final String type = typeSp.getSelectedItem().toString();
                        final String q = queryIn.getText().toString().trim();
                        status.setText("Buscando…");
                        async(new AsyncTask() {
                            @Override public void run() throws Exception {
                                JSONObject r = api.getObj("/api/stock/search?type="
                                        + type + "&q=" + enc(q) + "&limit=16");
                                final JSONArray items = r.optJSONArray("results");
                                final JSONObject keys = r.optJSONObject("keys_configured");
                                ui.post(new Runnable() {
                                    @Override public void run() {
                                        results.removeAllViews();
                                        status.setText((items == null ? 0 : items.length())
                                                + " resultados"
                                                + (keys != null
                                                        ? " · Pixabay "
                                                                + (keys.optBoolean("pixabay")
                                                                        ? "conectado ✅" : "sem chave")
                                                                + " · Pexels "
                                                                + (keys.optBoolean("pexels")
                                                                        ? "conectado ✅" : "sem chave")
                                                        : ""));
                                        if (items == null) return;
                                        for (int i = 0; i < items.length(); i++) {
                                            JSONObject it = items.optJSONObject(i);
                                            if (it != null) addStockRow(results, it, null);
                                        }
                                    }
                                });
                            }
                        });
                    }
                });
        root.addView(results);
        button(root, "Voltar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showHome(); }
        });
    }

    // --------------------------------------------------------------- modelos
    private void showModels() {
        final LinearLayout root = screen("Modelos por etapa");
        final TextView status = text(root, "Carregando catálogo…", 14, MUTED);
        final LinearLayout list = new LinearLayout(this);
        list.setOrientation(LinearLayout.VERTICAL);
        root.addView(list);
        button(root, "Voltar", CARD, new View.OnClickListener() {
            @Override public void onClick(View v) { showHome(); }
        });
        async(new AsyncTask() {
            @Override public void run() throws Exception {
                JSONObject r = api.getObj("/api/models");
                final JSONArray models = r.optJSONArray("models");
                final int available = r.optInt("available");
                final int total = r.optInt("total");
                ui.post(new Runnable() {
                    @Override public void run() {
                        status.setText(available + "/" + total
                                + " modelos ligados neste servidor"
                                + (onPod ? " (Pod GPU)" : " (controlador, sem GPU)")
                                + " — o resto aguarda GPU/chave.");
                        if (models == null) return;
                        String lastStage = "";
                        for (int i = 0; i < models.length(); i++) {
                            JSONObject m = models.optJSONObject(i);
                            if (m == null) continue;
                            if (!m.optString("stage").equals(lastStage)) {
                                lastStage = m.optString("stage");
                                label(list, lastStage.toUpperCase(Locale.US));
                            }
                            text(list, (m.optBoolean("available") ? "🟢 " : "⚪ ")
                                    + m.optString("name") + "\n"
                                    + m.optString("role") + "\n"
                                    + m.optString("license") + " · "
                                    + m.optString("hardware")
                                    + (m.optString("detail").isEmpty() ? ""
                                            : "\n" + m.optString("detail")),
                                    13, Color.WHITE);
                        }
                    }
                });
            }
        });
    }
}
