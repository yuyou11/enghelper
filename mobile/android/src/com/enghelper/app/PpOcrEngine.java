package com.enghelper.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.FloatBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

import ai.onnxruntime.OnnxTensor;
import ai.onnxruntime.OrtEnvironment;
import ai.onnxruntime.OrtSession;

/**
 * On-device text detection + recognition with the PP-OCRv6 tiny models.
 *
 * <p>The two ONNX graphs are shipped in {@code assets/ppocr/}: DBNet-style text
 * detection (1.7 MB) and a CTC recogniser (4.3 MB) with a 6.9k character
 * dictionary. Everything runs through onnxruntime on the CPU; no network or
 * cloud key is involved.</p>
 */
final class PpOcrEngine {
    private static final String TAG = "EngHelperOcr";

    private static final int DET_LIMIT = 1440;
    private static final float DET_THRESHOLD = 0.20f;
    private static final float DET_BOX_THRESHOLD = 0.40f;
    private static final float DET_UNCLIP_RATIO = 1.4f;
    private static final int REC_HEIGHT = 48;
    private static final int REC_MIN_WIDTH = 8;
    private static final int REC_MAX_WIDTH = 3200;

    private final OrtEnvironment environment;
    private final OrtSession detSession;
    private final OrtSession recSession;
    private final String[] dictionary;

    PpOcrEngine(Context context) throws Exception {
        environment = OrtEnvironment.getEnvironment();
        OrtSession.SessionOptions options = new OrtSession.SessionOptions();
        options.setIntraOpNumThreads(4);
        options.setInterOpNumThreads(1);
        options.setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT);
        detSession = environment.createSession(readAsset(context, "ppocr/det.onnx"), options);
        recSession = environment.createSession(readAsset(context, "ppocr/rec.onnx"), options);
        String[] lines = new String(readAsset(context, "ppocr/ppocr_keys.txt"),
                StandardCharsets.UTF_8).split("\n", -1);
        int count = lines.length;
        while (count > 0 && lines[count - 1].isEmpty()) {
            count -= 1;
        }
        dictionary = new String[count];
        for (int index = 0; index < count; index += 1) {
            dictionary[index] = lines[index];
        }
        Log.i(TAG, "PP-OCRv6 tiny ready, " + dictionary.length + " characters");
    }

    /** Release native ONNX sessions; the shared environment stays alive. */
    void close() {
        try {
            detSession.close();
        } catch (Exception ignored) {
            // already closed
        }
        try {
            recSession.close();
        } catch (Exception ignored) {
            // already closed
        }
    }

    /** Returns {"engine":"PP-OCRv6_tiny","lines":[{"text","score","box"}]}. */
    String recognize(Bitmap source) throws Exception {
        if (source == null) {
            throw new IllegalArgumentException("图片为空");
        }
        List<Box> boxes = detect(source);
        JSONArray lines = new JSONArray();
        for (Box box : boxes) {
            Recognized text = recognizeLine(source, box);
            if (text == null || text.text.isEmpty()) {
                continue;
            }
            if (text.text.length() <= 1 && text.score < 0.75f) {
                // Isolated paper noise: one weak character is never a useful word.
                continue;
            }
            JSONObject item = new JSONObject();
            item.put("text", text.text);
            item.put("score", Math.round(text.score * 1000) / 1000.0);
            JSONArray rect = new JSONArray();
            rect.put(box.left);
            rect.put(box.top);
            rect.put(box.right);
            rect.put(box.bottom);
            item.put("box", rect);
            lines.put(item);
        }
        JSONObject root = new JSONObject();
        root.put("engine", "PP-OCRv6_tiny");
        root.put("lines", lines);
        return root.toString();
    }

    // -- detection ---------------------------------------------------------
    private List<Box> detect(Bitmap source) throws Exception {
        int width = source.getWidth();
        int height = source.getHeight();
        float ratio = Math.min(1.0f, DET_LIMIT / (float) Math.max(width, height));
        int resizedWidth = Math.max(32, Math.round(width * ratio / 32.0f) * 32);
        int resizedHeight = Math.max(32, Math.round(height * ratio / 32.0f) * 32);
        Bitmap resized = Bitmap.createScaledBitmap(source, resizedWidth, resizedHeight, true);

        float[] input = new float[3 * resizedHeight * resizedWidth];
        int[] pixels = new int[resizedWidth * resizedHeight];
        resized.getPixels(pixels, 0, resizedWidth, 0, 0, resizedWidth, resizedHeight);
        int plane = resizedWidth * resizedHeight;
        for (int index = 0; index < pixels.length; index += 1) {
            int color = pixels[index];
            // Paddle pre-processing uses BGR channels and ImageNet statistics.
            input[index] = ((Color.blue(color) / 255.0f) - 0.406f) / 0.225f;
            input[plane + index] = ((Color.green(color) / 255.0f) - 0.456f) / 0.224f;
            input[2 * plane + index] = ((Color.red(color) / 255.0f) - 0.485f) / 0.229f;
        }
        if (resized != source) {
            resized.recycle();
        }

        long[] shape = new long[]{1, 3, resizedHeight, resizedWidth};
        float[] probability;
        int outHeight;
        int outWidth;
        try (OnnxTensor tensor = OnnxTensor.createTensor(environment, FloatBuffer.wrap(input), shape);
             OrtSession.Result result = detSession.run(Collections.singletonMap("x", tensor))) {
            OnnxTensor output = (OnnxTensor) result.get(0);
            long[] outShape = output.getInfo().getShape();
            outHeight = (int) outShape[2];
            outWidth = (int) outShape[3];
            FloatBuffer buffer = output.getFloatBuffer();
            probability = new float[outHeight * outWidth];
            buffer.get(probability);
        }

        List<Box> boxes = new ArrayList<>();
        boolean[] mask = new boolean[probability.length];
        for (int index = 0; index < probability.length; index += 1) {
            mask[index] = probability[index] >= DET_THRESHOLD;
        }
        boolean[] visited = new boolean[probability.length];
        int[] stack = new int[mask.length];
        float scaleX = width / (float) resizedWidth;
        float scaleY = height / (float) resizedHeight;

        for (int start = 0; start < mask.length; start += 1) {
            if (!mask[start] || visited[start]) {
                continue;
            }
            int stackSize = 0;
            stack[stackSize++] = start;
            visited[start] = true;
            int minX = Integer.MAX_VALUE;
            int minY = Integer.MAX_VALUE;
            int maxX = -1;
            int maxY = -1;
            int area = 0;
            double sum = 0;
            while (stackSize > 0) {
                int current = stack[--stackSize];
                int x = current % outWidth;
                int y = current / outWidth;
                area += 1;
                sum += probability[current];
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
                for (int dy = -1; dy <= 1; dy += 1) {
                    int ny = y + dy;
                    if (ny < 0 || ny >= outHeight) continue;
                    for (int dx = -1; dx <= 1; dx += 1) {
                        int nx = x + dx;
                        if (nx < 0 || nx >= outWidth) continue;
                        int next = ny * outWidth + nx;
                        if (mask[next] && !visited[next]) {
                            visited[next] = true;
                            stack[stackSize++] = next;
                        }
                    }
                }
            }
            float score = (float) (sum / Math.max(1, area));
            int boxWidth = maxX - minX + 1;
            int boxHeight = maxY - minY + 1;
            if (score < DET_BOX_THRESHOLD || boxWidth < 3 || boxHeight < 3) {
                continue;
            }
            float distance = (boxWidth * boxHeight) * DET_UNCLIP_RATIO
                    / (2.0f * (boxWidth + boxHeight));
            float left = Math.max(0, (minX - distance) * scaleX);
            float top = Math.max(0, (minY - distance) * scaleY);
            float right = Math.min(width, (maxX + 1 + distance) * scaleX);
            float bottom = Math.min(height, (maxY + 1 + distance) * scaleY);
            if (right - left < 4 || bottom - top < 4) {
                continue;
            }
            boxes.add(new Box(left, top, right, bottom, score));
        }

        boxes.sort(new Comparator<Box>() {
            @Override
            public int compare(Box a, Box b) {
                int byTop = Float.compare(a.top, b.top);
                if (Math.abs(a.top - b.top) > 8.0f) {
                    return byTop;
                }
                return Float.compare(a.left, b.left);
            }
        });
        return dropContained(boxes);
    }

    /** Remove duplicate detections whose centre falls inside a larger box. */
    private static List<Box> dropContained(List<Box> boxes) {
        List<Box> kept = new ArrayList<>();
        for (Box box : boxes) {
            boolean inside = false;
            for (Box other : boxes) {
                if (other == box || other.area() <= box.area() * 1.05f) {
                    continue;
                }
                float cx = (box.left + box.right) / 2.0f;
                float cy = (box.top + box.bottom) / 2.0f;
                float margin = 0.04f
                        * ((other.right - other.left) + (other.bottom - other.top)) / 2.0f;
                if (cx >= other.left - margin && cx <= other.right + margin
                        && cy >= other.top - margin && cy <= other.bottom + margin) {
                    inside = true;
                    break;
                }
            }
            if (!inside) {
                kept.add(box);
            }
        }
        return kept;
    }

    // -- recognition -------------------------------------------------------
    private Recognized recognizeLine(Bitmap source, Box box) throws Exception {
        int left = Math.max(0, Math.round(box.left));
        int top = Math.max(0, Math.round(box.top));
        int right = Math.min(source.getWidth(), Math.round(box.right));
        int bottom = Math.min(source.getHeight(), Math.round(box.bottom));
        if (right - left < 4 || bottom - top < 4) {
            return null;
        }
        Bitmap crop = Bitmap.createBitmap(source, left, top, right - left, bottom - top);
        int cropWidth = crop.getWidth();
        int cropHeight = crop.getHeight();
        int width = Math.round(cropWidth * (float) REC_HEIGHT / cropHeight);
        width = Math.max(REC_MIN_WIDTH, Math.min(REC_MAX_WIDTH, width));
        Bitmap resized = Bitmap.createScaledBitmap(crop, width, REC_HEIGHT, true);
        if (resized != crop) {
            crop.recycle();
        }

        float[] input = new float[3 * REC_HEIGHT * width];
        int[] pixels = new int[width * REC_HEIGHT];
        resized.getPixels(pixels, 0, width, 0, 0, width, REC_HEIGHT);
        resized.recycle();
        int plane = width * REC_HEIGHT;
        for (int index = 0; index < pixels.length; index += 1) {
            int color = pixels[index];
            input[index] = Color.blue(color) / 127.5f - 1.0f;
            input[plane + index] = Color.green(color) / 127.5f - 1.0f;
            input[2 * plane + index] = Color.red(color) / 127.5f - 1.0f;
        }

        long[] shape = new long[]{1, 3, REC_HEIGHT, width};
        int frames;
        int classes = dictionary.length + 2;
        float[][] output;
        try (OnnxTensor tensor = OnnxTensor.createTensor(environment, FloatBuffer.wrap(input), shape);
             OrtSession.Result result = recSession.run(Collections.singletonMap("x", tensor))) {
            OnnxTensor tensorOut = (OnnxTensor) result.get(0);
            long[] outShape = tensorOut.getInfo().getShape();
            frames = (int) outShape[1];
            classes = (int) outShape[2];
            FloatBuffer buffer = tensorOut.getFloatBuffer();
            float[] flat = new float[frames * classes];
            buffer.get(flat);
            output = new float[frames][classes];
            for (int frame = 0; frame < frames; frame += 1) {
                System.arraycopy(flat, frame * classes, output[frame], 0, classes);
            }
        }

        StringBuilder text = new StringBuilder();
        double scoreSum = 0;
        int kept = 0;
        int previous = -1;
        for (int frame = 0; frame < frames; frame += 1) {
            int best = 0;
            float bestValue = output[frame][0];
            for (int klass = 1; klass < classes; klass += 1) {
                if (output[frame][klass] > bestValue) {
                    bestValue = output[frame][klass];
                    best = klass;
                }
            }
            if (best != previous && best != 0) {
                if (best == dictionary.length + 1) {
                    text.append(' ');
                } else if (best <= dictionary.length) {
                    text.append(dictionary[best - 1]);
                }
                scoreSum += bestValue;
                kept += 1;
            }
            previous = best;
        }
        String cleaned = text.toString().replaceAll("\\s+", " ").trim();
        if (cleaned.isEmpty()) {
            return null;
        }
        return new Recognized(cleaned, kept > 0 ? (float) (scoreSum / kept) : 0.0f);
    }

    // -- helpers -----------------------------------------------------------
    private static byte[] readAsset(Context context, String path) throws Exception {
        try (InputStream input = context.getAssets().open(path);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[16 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
            return output.toByteArray();
        }
    }

    private static final class Box {
        final float left;
        final float top;
        final float right;
        final float bottom;
        final float score;

        Box(float left, float top, float right, float bottom, float score) {
            this.left = left;
            this.top = top;
            this.right = right;
            this.bottom = bottom;
            this.score = score;
        }

        float area() {
            return Math.max(1.0f, (right - left) * (bottom - top));
        }
    }

    private static final class Recognized {
        final String text;
        final float score;

        Recognized(String text, float score) {
            this.text = text;
            this.score = score;
        }
    }
}
