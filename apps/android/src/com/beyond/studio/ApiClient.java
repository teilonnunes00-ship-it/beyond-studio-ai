package com.beyond.studio;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.LruCache;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/**
 * Cliente HTTP do backend Beyond (controlador ou Pod GPU).
 * Java puro + HttpURLConnection + org.json, sem dependências.
 */
public class ApiClient {

    public String baseUrl;
    public String token;

    private static final LruCache<String, Bitmap> IMG_CACHE =
            new LruCache<String, Bitmap>(24 * 1024 * 1024) {
                @Override protected int sizeOf(String k, Bitmap v) {
                    return v.getByteCount();
                }
            };

    public ApiClient(String baseUrl, String token) {
        this.baseUrl = normalize(baseUrl);
        this.token = token == null ? "" : token;
    }

    public static String normalize(String url) {
        if (url == null) return "";
        url = url.trim();
        while (url.endsWith("/")) url = url.substring(0, url.length() - 1);
        return url;
    }

    public static class ApiException extends Exception {
        public final int code;
        public ApiException(int code, String msg) {
            super(msg);
            this.code = code;
        }
    }

    private HttpURLConnection open(String path, String method) throws Exception {
        URL url = new URL(baseUrl + path);
        HttpURLConnection c = (HttpURLConnection) url.openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(15000);
        c.setReadTimeout(60000);
        c.setRequestProperty("Accept", "application/json");
        if (!token.isEmpty()) {
            c.setRequestProperty("Authorization", "Bearer " + token);
        }
        return c;
    }

    private String readAll(InputStream in) throws Exception {
        BufferedReader r = new BufferedReader(
                new InputStreamReader(in, StandardCharsets.UTF_8));
        StringBuilder sb = new StringBuilder();
        char[] buf = new char[8192];
        int n;
        while ((n = r.read(buf)) > 0) sb.append(buf, 0, n);
        r.close();
        return sb.toString();
    }

    /** Requisição JSON; devolve JSONObject ou JSONArray (como Object). */
    public Object request(String method, String path, JSONObject body)
            throws Exception {
        HttpURLConnection c = open(path, method);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            OutputStream os = c.getOutputStream();
            os.write(body.toString().getBytes(StandardCharsets.UTF_8));
            os.close();
        }
        int code = c.getResponseCode();
        InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
        String text = in == null ? "" : readAll(in);
        if (code >= 400) {
            // Mensagem em português p/ tela — nunca JSON cru.
            String detail = "";
            try {
                Object d = new JSONObject(text).opt("detail");
                if (d instanceof String) {
                    detail = (String) d;
                } else if (d instanceof JSONObject) {
                    JSONObject o = (JSONObject) d;
                    detail = o.optString("detail",
                            o.optString("message", ""));
                } else if (d instanceof JSONArray
                        && ((JSONArray) d).length() > 0) {
                    Object first = ((JSONArray) d).opt(0);
                    if (first instanceof JSONObject) {
                        detail = ((JSONObject) first)
                                .optString("msg", "");
                    } else if (first instanceof String) {
                        detail = (String) first;
                    }
                }
            } catch (Exception ignored) { }
            if (detail == null || detail.trim().isEmpty()
                    || detail.trim().startsWith("{")
                    || detail.trim().startsWith("[")) {
                detail = "o servidor recusou o pedido (código "
                        + code + "). Tente de novo.";
            }
            throw new ApiException(code, friendly(code, detail.trim()));
        }
        text = text.trim();
        if (text.startsWith("[")) return new JSONArray(text);
        if (text.startsWith("{")) return new JSONObject(text);
        return new JSONObject();
    }

    private String friendly(int code, String detail) {
        if (code == 401) return "Sessão expirada ou login incorreto. "
                + "Confira e-mail/senha e conecte de novo.";
        if (code == 404) return "Não encontrado no servidor (404). " + detail;
        if (code == 409) return detail;
        if (code >= 502 && code <= 504) return "Conexão com o servidor "
                + "caiu por um instante (túnel). Toque de novo.";
        return "Servidor respondeu " + code + ": " + detail;
    }

    /** Avisa a UI a cada nova tentativa (ex.: toast "tentando de novo"). */
    public interface RetryListener { void onRetry(int attempt, int total); }
    public RetryListener retryListener;

    private static boolean retryable(Exception e) {
        if (e instanceof ApiException) {
            int c = ((ApiException) e).code;
            return c == 502 || c == 503 || c == 504;
        }
        return e instanceof java.io.IOException;
    }

    /**
     * Como request(), mas insiste em queda de túnel/rede (502/503/504 ou
     * IOException): até 5 tentativas em ~30s. Para login, status e
     * ligar/desligar GPU — o servidor é idempotente nessas ações.
     */
    public Object requestResilient(String method, String path, JSONObject body)
            throws Exception {
        final int total = 5;
        final long[] waits = {2000, 4000, 7000, 10000};
        Exception last = null;
        for (int attempt = 1; attempt <= total; attempt++) {
            try {
                return request(method, path, body);
            } catch (Exception e) {
                last = e;
                if (!retryable(e) || attempt == total) break;
                if (retryListener != null) {
                    retryListener.onRetry(attempt + 1, total);
                }
                Thread.sleep(waits[attempt - 1]);
            }
        }
        if (last instanceof ApiException
                && ((ApiException) last).code >= 502) {
            throw new ApiException(((ApiException) last).code,
                    "A conexão com o servidor caiu (túnel fora do ar) e "
                    + "não voltou em 5 tentativas. Espere um minuto e "
                    + "toque de novo — nada foi cobrado.");
        }
        throw last;
    }

    public JSONObject getObjResilient(String path) throws Exception {
        return (JSONObject) requestResilient("GET", path, null);
    }

    public JSONObject postResilient(String path, JSONObject body)
            throws Exception {
        return (JSONObject) requestResilient("POST", path,
                body == null ? new JSONObject() : body);
    }

    public JSONObject getObj(String path) throws Exception {
        return (JSONObject) request("GET", path, null);
    }

    public JSONArray getArr(String path) throws Exception {
        Object o = request("GET", path, null);
        return o instanceof JSONArray ? (JSONArray) o : new JSONArray();
    }

    public JSONObject post(String path, JSONObject body) throws Exception {
        return (JSONObject) request("POST", path, body == null ? new JSONObject() : body);
    }

    public JSONObject put(String path, JSONObject body) throws Exception {
        return (JSONObject) request("PUT", path, body);
    }

    /** Baixa arquivo (vídeo) com progresso 0-100. */
    public interface Progress { void onPct(int pct); }

    public File download(String path, File dest, Progress progress)
            throws Exception {
        HttpURLConnection c = open(path, "GET");
        c.setReadTimeout(120000);
        int code = c.getResponseCode();
        if (code >= 400) throw new ApiException(code, "Download falhou (" + code + ")");
        long total = c.getContentLengthLong();
        InputStream in = c.getInputStream();
        FileOutputStream out = new FileOutputStream(dest);
        byte[] buf = new byte[65536];
        long done = 0;
        int n, lastPct = -1;
        while ((n = in.read(buf)) > 0) {
            out.write(buf, 0, n);
            done += n;
            if (progress != null && total > 0) {
                int pct = (int) (done * 100 / total);
                if (pct != lastPct) {
                    lastPct = pct;
                    progress.onPct(pct);
                }
            }
        }
        out.close();
        in.close();
        return dest;
    }

    /** Miniatura com cache em memória; aceita URL absoluta ou caminho da API. */
    public Bitmap image(String urlOrPath) {
        if (urlOrPath == null || urlOrPath.isEmpty()) return null;
        String url = urlOrPath.startsWith("http")
                ? urlOrPath : baseUrl + urlOrPath;
        Bitmap cached = IMG_CACHE.get(url);
        if (cached != null) return cached;
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setConnectTimeout(10000);
            c.setReadTimeout(20000);
            if (!urlOrPath.startsWith("http") && !token.isEmpty()) {
                c.setRequestProperty("Authorization", "Bearer " + token);
            }
            InputStream in = c.getInputStream();
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = 2;
            Bitmap bmp = BitmapFactory.decodeStream(in, null, opts);
            in.close();
            if (bmp != null) IMG_CACHE.put(url, bmp);
            return bmp;
        } catch (Exception e) {
            return null;
        }
    }
}
