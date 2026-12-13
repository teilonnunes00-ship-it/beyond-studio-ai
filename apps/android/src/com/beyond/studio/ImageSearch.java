package com.beyond.studio;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.List;

/**
 * Busca de imagens reais nos bancos gratuitos SEM chave usados no projeto:
 * NASA Library, Wikimedia Commons e Openverse. Retorna null se tudo falhar
 * (offline/sem resultado) — o render usa fundo gerado localmente.
 */
public class ImageSearch {

    private static final String UA = "BeyondStudioAI/1.0 (Android; contato: uso pessoal)";

    /** Resultado: bitmap já cortado para o aspecto alvo + crédito da fonte. */
    public static class Result {
        public Bitmap bitmap;
        public String credit;
    }

    public static Result fetch(String query, int seed, int targetW, int targetH) {
        // Rotaciona a ordem das fontes por cena para variar o visual.
        int start = Math.abs(seed) % 3;
        for (int k = 0; k < 3; k++) {
            int source = (start + k) % 3;
            try {
                List<String[]> candidates;
                if (source == 0) candidates = nasa(query);
                else if (source == 1) candidates = wikimedia(query);
                else candidates = openverse(query);
                for (int i = 0; i < candidates.size(); i++) {
                    String[] c = candidates.get((Math.abs(seed) + i) % candidates.size());
                    Bitmap bmp = download(c[0], targetW, targetH);
                    if (bmp != null) {
                        Result r = new Result();
                        r.bitmap = bmp;
                        r.credit = c[1];
                        return r;
                    }
                }
            } catch (Exception ignored) {
                // tenta a próxima fonte
            }
        }
        return null;
    }

    private static List<String[]> nasa(String query) throws Exception {
        String url = "https://images-api.nasa.gov/search?media_type=image&page_size=12&q="
                + URLEncoder.encode(query, "UTF-8");
        JSONObject root = new JSONObject(httpGetString(url));
        JSONArray items = root.getJSONObject("collection").getJSONArray("items");
        List<String[]> out = new ArrayList<String[]>();
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.getJSONObject(i);
            JSONArray links = item.optJSONArray("links");
            if (links == null || links.length() == 0) continue;
            String href = links.getJSONObject(0).optString("href", "");
            if (href.startsWith("http")) out.add(new String[]{href, "NASA"});
        }
        return out;
    }

    private static List<String[]> wikimedia(String query) throws Exception {
        String url = "https://commons.wikimedia.org/w/api.php?action=query&format=json"
                + "&generator=search&gsrnamespace=6&gsrlimit=12"
                + "&gsrsearch=" + URLEncoder.encode(query + " filetype:bitmap", "UTF-8")
                + "&prop=imageinfo&iiprop=url|mime|size&iiurlwidth=1280";
        JSONObject root = new JSONObject(httpGetString(url));
        JSONObject pages = root.optJSONObject("query") == null ? null
                : root.getJSONObject("query").optJSONObject("pages");
        List<String[]> out = new ArrayList<String[]>();
        if (pages == null) return out;
        JSONArray names = pages.names();
        if (names == null) return out;
        for (int i = 0; i < names.length(); i++) {
            JSONObject page = pages.getJSONObject(names.getString(i));
            JSONArray info = page.optJSONArray("imageinfo");
            if (info == null || info.length() == 0) continue;
            JSONObject ii = info.getJSONObject(0);
            String mime = ii.optString("mime", "");
            if (!mime.equals("image/jpeg") && !mime.equals("image/png")) continue;
            String thumb = ii.optString("thumburl", "");
            if (thumb.startsWith("http"))
                out.add(new String[]{thumb, "Wikimedia Commons"});
        }
        return out;
    }

    private static List<String[]> openverse(String query) throws Exception {
        String url = "https://api.openverse.org/v1/images/?page_size=12&license_type=all&q="
                + URLEncoder.encode(query, "UTF-8");
        JSONObject root = new JSONObject(httpGetString(url));
        JSONArray results = root.optJSONArray("results");
        List<String[]> out = new ArrayList<String[]>();
        if (results == null) return out;
        for (int i = 0; i < results.length(); i++) {
            JSONObject r = results.getJSONObject(i);
            String img = r.optString("url", "");
            if (img.startsWith("http")) out.add(new String[]{img, "Openverse"});
        }
        return out;
    }

    private static Bitmap download(String url, int targetW, int targetH) {
        try {
            byte[] bytes = httpGetBytes(url, 8 * 1024 * 1024);
            if (bytes == null) return null;
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeByteArray(bytes, 0, bytes.length, bounds);
            if (bounds.outWidth < 320 || bounds.outHeight < 320) return null;
            int sample = 1;
            while (bounds.outWidth / (sample * 2) >= targetW
                    && bounds.outHeight / (sample * 2) >= targetH) {
                sample *= 2;
            }
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inSampleSize = sample;
            Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length, opts);
            if (bmp == null) return null;
            return centerCropScale(bmp, targetW, targetH);
        } catch (Exception e) {
            return null;
        }
    }

    /** Corta no aspecto alvo e escala para 115% (margem p/ Ken Burns). */
    private static Bitmap centerCropScale(Bitmap src, int targetW, int targetH) {
        float targetAspect = targetW / (float) targetH;
        int w = src.getWidth(), h = src.getHeight();
        int cropW = w, cropH = h;
        if (w / (float) h > targetAspect) cropW = (int) (h * targetAspect);
        else cropH = (int) (w / targetAspect);
        int x = (w - cropW) / 2, y = (h - cropH) / 2;
        Bitmap cropped = Bitmap.createBitmap(src, x, y, cropW, cropH);
        int outW = (int) (targetW * 1.15f), outH = (int) (targetH * 1.15f);
        Bitmap scaled = Bitmap.createScaledBitmap(cropped, outW, outH, true);
        if (cropped != src) cropped.recycle();
        src.recycle();
        return scaled;
    }

    private static String httpGetString(String url) throws Exception {
        byte[] b = httpGetBytes(url, 2 * 1024 * 1024);
        if (b == null) throw new Exception("sem resposta");
        return new String(b, "UTF-8");
    }

    private static byte[] httpGetBytes(String url, int maxBytes) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setConnectTimeout(8000);
        conn.setReadTimeout(12000);
        conn.setRequestProperty("User-Agent", UA);
        conn.setInstanceFollowRedirects(true);
        try {
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) return null;
            InputStream in = conn.getInputStream();
            try {
                ByteArrayOutputStream bos = new ByteArrayOutputStream();
                byte[] buf = new byte[16384];
                int n;
                while ((n = in.read(buf)) > 0) {
                    bos.write(buf, 0, n);
                    if (bos.size() > maxBytes) return null;
                }
                return bos.toByteArray();
            } finally {
                in.close();
            }
        } finally {
            conn.disconnect();
        }
    }
}
