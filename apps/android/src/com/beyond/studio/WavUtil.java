package com.beyond.studio;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** Leitura de WAV PCM16 (saída do TextToSpeech) e escrita de silêncio. */
public class WavUtil {

    public static class Wav {
        public int sampleRate;
        public int channels;
        public short[] samples; // intercalados
    }

    public static Wav read(File f) throws IOException {
        byte[] all = readAll(f);
        if (all.length < 44 || !startsWith(all, "RIFF")) throw new IOException("WAV inválido");
        Wav w = new Wav();
        int pos = 12;
        byte[] data = null;
        while (pos + 8 <= all.length) {
            String id = new String(all, pos, 4, "US-ASCII");
            int size = leInt(all, pos + 4);
            int body = pos + 8;
            if (size < 0 || body + size > all.length) size = all.length - body;
            if ("fmt ".equals(id) && size >= 16) {
                w.channels = leShort(all, body + 2);
                w.sampleRate = leInt(all, body + 4);
            } else if ("data".equals(id)) {
                data = new byte[size];
                System.arraycopy(all, body, data, 0, size);
            }
            pos = body + size + (size % 2);
        }
        if (data == null || w.sampleRate <= 0 || w.channels <= 0)
            throw new IOException("WAV sem dados");
        int n = data.length / 2;
        w.samples = new short[n];
        for (int i = 0; i < n; i++) {
            w.samples[i] = (short) ((data[i * 2] & 0xFF) | (data[i * 2 + 1] << 8));
        }
        return w;
    }

    public static double durationSec(File f) {
        try {
            Wav w = read(f);
            return (w.samples.length / (double) w.channels) / w.sampleRate;
        } catch (Exception e) {
            return 0;
        }
    }

    /** Converte para mono 44.1kHz (formato do encoder AAC). */
    public static short[] toMono44100(Wav w) {
        int frames = w.samples.length / w.channels;
        short[] mono = new short[frames];
        for (int i = 0; i < frames; i++) {
            int sum = 0;
            for (int c = 0; c < w.channels; c++) sum += w.samples[i * w.channels + c];
            mono[i] = (short) (sum / w.channels);
        }
        if (w.sampleRate == 44100) return mono;
        int outLen = (int) ((long) frames * 44100 / w.sampleRate);
        short[] out = new short[outLen];
        for (int i = 0; i < outLen; i++) {
            double src = i * (double) w.sampleRate / 44100.0;
            int i0 = (int) src;
            int i1 = Math.min(i0 + 1, frames - 1);
            double frac = src - i0;
            out[i] = (short) (mono[i0] * (1 - frac) + mono[i1] * frac);
        }
        return out;
    }

    public static void writeSilence(File f, double seconds, int sampleRate) throws IOException {
        int frames = (int) (seconds * sampleRate);
        int dataSize = frames * 2;
        FileOutputStream out = new FileOutputStream(f);
        try {
            writeAscii(out, "RIFF"); writeLeInt(out, 36 + dataSize);
            writeAscii(out, "WAVE"); writeAscii(out, "fmt ");
            writeLeInt(out, 16); writeLeShort(out, 1); writeLeShort(out, 1);
            writeLeInt(out, sampleRate); writeLeInt(out, sampleRate * 2);
            writeLeShort(out, 2); writeLeShort(out, 16);
            writeAscii(out, "data"); writeLeInt(out, dataSize);
            byte[] zeros = new byte[8192];
            int left = dataSize;
            while (left > 0) {
                int n = Math.min(left, zeros.length);
                out.write(zeros, 0, n);
                left -= n;
            }
        } finally {
            out.close();
        }
    }

    private static byte[] readAll(File f) throws IOException {
        InputStream in = new FileInputStream(f);
        try {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
            return bos.toByteArray();
        } finally {
            in.close();
        }
    }

    private static boolean startsWith(byte[] b, String s) {
        for (int i = 0; i < s.length(); i++) if (b[i] != (byte) s.charAt(i)) return false;
        return true;
    }

    private static int leInt(byte[] b, int off) {
        return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8)
                | ((b[off + 2] & 0xFF) << 16) | ((b[off + 3] & 0xFF) << 24);
    }

    private static int leShort(byte[] b, int off) {
        return (b[off] & 0xFF) | ((b[off + 1] & 0xFF) << 8);
    }

    private static void writeAscii(FileOutputStream out, String s) throws IOException {
        out.write(s.getBytes("US-ASCII"));
    }

    private static void writeLeInt(FileOutputStream out, int v) throws IOException {
        out.write(v & 0xFF); out.write((v >> 8) & 0xFF);
        out.write((v >> 16) & 0xFF); out.write((v >> 24) & 0xFF);
    }

    private static void writeLeShort(FileOutputStream out, int v) throws IOException {
        out.write(v & 0xFF); out.write((v >> 8) & 0xFF);
    }
}
