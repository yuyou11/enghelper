package com.enghelper.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Handler;
import android.util.Base64;
import android.view.View;
import android.os.Looper;
import android.util.Log;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Iterator;
import java.util.concurrent.ExecutorService;
import java.util.zip.GZIPInputStream;
import java.util.concurrent.Executors;

/** The only bridge between the WebView UI and the Android platform. */
public class WebBridge {
    private static final String TAG = "EngHelperBridge";
    private final Activity activity;
    private final WebView webView;
    private final ExecutorService executor = Executors.newFixedThreadPool(3);
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    private volatile String pendingPhotoId;
    private volatile int statusInsetCss = 0;
    private volatile int bottomInsetCss = 0;
    private volatile String pendingExportContent;
    private volatile String pendingExportBase64;
    private volatile String pendingExportName;
    private volatile PpOcrEngine ocrEngine;
    private final Object ocrLock = new Object();

    WebBridge(Activity activity, WebView webView) {
        this.activity = activity;
        this.webView = webView;
    }

    // -- assets & storage -------------------------------------------------
    @JavascriptInterface
    public String readAsset(String path) {
        try (InputStream input = activity.getAssets().open(path)) {
            return readAll(input, 24 * 1024 * 1024);
        } catch (Exception error) {
            throw new RuntimeException("无法读取内置资源：" + path);
        }
    }

    /** Binary asset as base64; used by the fuzzy BK-tree index (fuzzy.bin). */
    @JavascriptInterface
    public String readAssetBase64(String path) {
        try (InputStream input = activity.getAssets().open(path)) {
            ByteArrayOutputStream output = new ByteArrayOutputStream();
            byte[] buffer = new byte[16 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
            return Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP);
        } catch (Exception error) {
            throw new RuntimeException("无法读取内置资源：" + path);
        }
    }

    private static final long DATA_READ_LIMIT = 64L * 1024 * 1024;

    private File dataFile() {
        return new File(activity.getFilesDir(), "enghelper.json");
    }

    private File backupFile() {
        return new File(activity.getFilesDir(), "enghelper.json.bak");
    }

    @JavascriptInterface
    public String loadData() {
        File target = dataFile();
        File backup = backupFile();
        if (!target.exists()) {
            if (backup.exists()) {
                try (InputStream input = new FileInputStream(backup)) {
                    return readAll(input, DATA_READ_LIMIT);
                } catch (Exception error) {
                    throw new IllegalStateException("读取备份数据失败：" + error.getMessage());
                }
            }
            return "";
        }
        try (InputStream input = new FileInputStream(target)) {
            return readAll(input, DATA_READ_LIMIT);
        } catch (Exception error) {
            Log.w(TAG, "loadData failed", error);
            // Never report a read failure as "no data": the caller would
            // otherwise start empty and overwrite the file on the next save.
            throw new IllegalStateException("读取本地数据失败：" + error.getMessage());
        }
    }

    @JavascriptInterface
    public boolean saveData(String json) {
        File directory = activity.getFilesDir();
        File target = dataFile();
        File backup = backupFile();
        File temporary = new File(directory, "enghelper.json.tmp");
        try (FileOutputStream output = new FileOutputStream(temporary)) {
            output.write(json == null ? new byte[0] : json.getBytes(StandardCharsets.UTF_8));
            output.getFD().sync();
        } catch (Exception error) {
            Log.w(TAG, "saveData failed", error);
            return false;
        }
        // Keep the previous good copy, then swap the new one in.
        if (target.exists() && target.length() > 0) {
            if (backup.exists() && !backup.delete()) {
                Log.w(TAG, "cannot replace backup");
            }
            if (!target.renameTo(backup)) {
                Log.w(TAG, "cannot rotate backup, saving without one");
            }
        }
        if (temporary.renameTo(target)) {
            return true;
        }
        try {
            copyFile(temporary, target);
            if (!temporary.delete()) {
                temporary.deleteOnExit();
            }
            return true;
        } catch (Exception error) {
            Log.w(TAG, "saveData rename failed", error);
            // Try to put the backup back so the next launch can restore it.
            if (!target.exists() && backup.exists()) {
                try {
                    copyFile(backup, target);
                } catch (Exception restoreError) {
                    Log.w(TAG, "restore after failed save failed", restoreError);
                }
            }
            return false;
        }
    }

    // -- auxiliary stores -------------------------------------------------
    /* The sync fingerprint snapshot and the cloud-dictionary cache are large
       and change independently of the wordbooks; they live in their own files
       so a one-word edit does not rewrite megabytes of state. */
    private File auxFile(String name) {
        String safe = name == null ? "" : name.replaceAll("[^A-Za-z0-9_-]", "");
        if (safe.isEmpty() || safe.length() > 40) {
            throw new IllegalArgumentException("aux name must be 1-40 [A-Za-z0-9_-]");
        }
        return new File(activity.getFilesDir(), "aux-" + safe + ".json");
    }

    @JavascriptInterface
    public String loadAux(String name) {
        File file = auxFile(name);
        if (!file.exists()) {
            return "";
        }
        try (InputStream input = new FileInputStream(file)) {
            return readAll(input, DATA_READ_LIMIT);
        } catch (Exception error) {
            Log.w(TAG, "loadAux failed: " + name, error);
            return "";
        }
    }

    @JavascriptInterface
    public boolean saveAux(String name, String json) {
        File file;
        try {
            file = auxFile(name);
        } catch (IllegalArgumentException error) {
            Log.w(TAG, "saveAux rejected", error);
            return false;
        }
        File temporary = new File(file.getParentFile(), file.getName() + ".tmp");
        try (FileOutputStream output = new FileOutputStream(temporary)) {
            output.write(json == null ? new byte[0] : json.getBytes(StandardCharsets.UTF_8));
            output.getFD().sync();
        } catch (Exception error) {
            Log.w(TAG, "saveAux failed: " + name, error);
            return false;
        }
        if (temporary.renameTo(file)) {
            return true;
        }
        try {
            copyFile(temporary, file);
            temporary.delete();
            return true;
        } catch (Exception error) {
            Log.w(TAG, "saveAux rename failed: " + name, error);
            temporary.delete();
            return false;
        }
    }

    /** Delete the state file, its backup and any temp file. */
    @JavascriptInterface
    public boolean resetData() {
        boolean ok = true;
        File[] aux = activity.getFilesDir().listFiles((dir, name) ->
                name.startsWith("aux-") && name.endsWith(".json"));
        if (aux != null) {
            for (File file : aux) {
                if (!file.delete()) {
                    Log.w(TAG, "cannot delete " + file.getName());
                }
            }
        }
        for (String name : new String[]{"enghelper.json", "enghelper.json.bak", "enghelper.json.tmp"}) {
            File file = new File(activity.getFilesDir(), name);
            if (file.exists() && !file.delete()) {
                ok = false;
            }
        }
        return ok;
    }

    /** Restore the previous good copy over the current state file. */
    @JavascriptInterface
    public boolean restoreBackup() {
        File backup = backupFile();
        if (!backup.exists() || backup.length() == 0) {
            return false;
        }
        try {
            copyFile(backup, dataFile());
            // The snapshot/cache describe the state that was just replaced;
            // keeping them would make the next sync diff lie.
            File[] aux = activity.getFilesDir().listFiles((dir, name) ->
                    name.startsWith("aux-") && name.endsWith(".json"));
            if (aux != null) {
                for (File file : aux) {
                    if (!file.delete()) {
                        Log.w(TAG, "cannot delete " + file.getName());
                    }
                }
            }
            return true;
        } catch (Exception error) {
            Log.w(TAG, "restoreBackup failed", error);
            return false;
        }
    }

    private static void copyFile(File source, File target) throws Exception {
        try (InputStream input = new FileInputStream(source);
             OutputStream output = new FileOutputStream(target)) {
            byte[] buffer = new byte[16 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
            output.flush();
        }
    }

    @JavascriptInterface
    public String platform() {
        return "android";
    }

    /** The installed APK's versionName, so the About page never goes stale. */
    @JavascriptInterface
    public String appVersion() {
        try {
            return activity.getPackageManager()
                    .getPackageInfo(activity.getPackageName(), 0).versionName;
        } catch (Exception error) {
            Log.w(TAG, "cannot read versionName", error);
            return "";
        }
    }

    // -- HTTP -------------------------------------------------------------
    @JavascriptInterface
    public void httpRequestAsync(String id, String method, String url, String headersJson, String body) {
        executor.execute(() -> {
            int status = 0;
            String text = "";
            String error = null;
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL(url).openConnection();
                String verb = method == null || method.isEmpty() ? "GET" : method.toUpperCase();
                connection.setRequestMethod(verb);
                connection.setConnectTimeout(20000);
                connection.setReadTimeout(120000);
                connection.setInstanceFollowRedirects(true);
                connection.setRequestProperty("User-Agent", "EngHelper-Android/1.0 (Linux; Android)");
                connection.setRequestProperty("Accept-Encoding", "gzip");
                if (headersJson != null && !headersJson.isEmpty()) {
                    JSONObject headers = new JSONObject(headersJson);
                    for (Iterator<String> keys = headers.keys(); keys.hasNext(); ) {
                        String key = keys.next();
                        connection.setRequestProperty(key, headers.optString(key, ""));
                    }
                }
                if (body != null && !body.isEmpty() && !"GET".equals(verb) && !"HEAD".equals(verb)) {
                    byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                    connection.setDoOutput(true);
                    connection.setFixedLengthStreamingMode(bytes.length);
                    try (OutputStream output = connection.getOutputStream()) {
                        output.write(bytes);
                    }
                }
                status = connection.getResponseCode();
                InputStream stream = status >= 400 ? connection.getErrorStream() : connection.getInputStream();
                String contentEncoding = connection.getContentEncoding();
                if (stream != null && contentEncoding != null
                        && contentEncoding.toLowerCase().contains("gzip")) {
                    stream = new GZIPInputStream(stream);
                }
                if (stream != null) {
                    try (InputStream input = stream) {
                        text = readAll(input, 8 * 1024 * 1024);
                    }
                }
            } catch (Exception failure) {
                error = failure.getClass().getSimpleName() + ": " + failure.getMessage();
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
            final int finalStatus = status;
            final String finalText = text;
            final String finalError = error;
            evaluate("window.__httpDone(" + JSONObject.quote(id) + "," + finalStatus + ","
                    + JSONObject.quote(finalText) + ","
                    + (finalError == null ? "null" : JSONObject.quote(finalError)) + ");");
        });
    }

    // -- on-device OCR ----------------------------------------------------
    @JavascriptInterface
    public boolean ocrAvailable() {
        return true;
    }

    /**
     * Runs PP-OCRv6 tiny on a base64 JPEG/PNG and answers through
     * {@code window.__ocrDone(id, json, error)}.
     */
    @JavascriptInterface
    public void ocrRecognizeAsync(String id, String base64) {
        executor.execute(() -> {
            String json = null;
            String error = null;
            try {
                byte[] bytes = Base64.decode(base64 == null ? "" : base64, Base64.DEFAULT);
                Bitmap bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
                if (bitmap == null) {
                    throw new IllegalArgumentException("无法解码图片");
                }
                PpOcrEngine engine = ocrEngine;
                if (engine == null) {
                    synchronized (ocrLock) {
                        if (ocrEngine == null) {
                            ocrEngine = new PpOcrEngine(activity);
                        }
                        engine = ocrEngine;
                    }
                }
                try {
                    json = engine.recognize(bitmap);
                } finally {
                    if (bitmap != null && !bitmap.isRecycled()) {
                        bitmap.recycle();
                    }
                }
            } catch (Throwable failure) {
                error = failure.getClass().getSimpleName() + ": " + failure.getMessage();
                Log.e(TAG, "local OCR failed", failure);
            }
            evaluate("window.__ocrDone(" + JSONObject.quote(id == null ? "" : id) + ","
                    + (json == null ? "null" : JSONObject.quote(json)) + ","
                    + (error == null ? "null" : JSONObject.quote(error)) + ");");
        });
    }

    // -- file export ------------------------------------------------------
    @JavascriptInterface
    public void exportFile(String name, String mime, String content) {
        pendingExportName = name;
        pendingExportContent = content;
        pendingExportBase64 = null;
        startExport(name, mime);
    }

    /** Binary export (docx / xlsx): JS passes the file as base64. */
    @JavascriptInterface
    public void exportFileBase64(String name, String mime, String base64) {
        pendingExportName = name;
        pendingExportContent = null;
        pendingExportBase64 = base64;
        startExport(name, mime);
    }

    private void startExport(String name, String mime) {
        String type = mime == null || mime.isEmpty() ? "application/octet-stream" : mime;
        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(type);
        intent.putExtra(Intent.EXTRA_TITLE, name);
        mainHandler.post(() -> {
            try {
                activity.startActivityForResult(intent, MainActivity.REQ_EXPORT);
            } catch (Exception error) {
                finishExport(null);
            }
        });
    }

    void finishExport(Intent data) {
        Uri uri = data == null ? null : data.getData();
        final String name = pendingExportName == null ? "" : pendingExportName;
        final String content = pendingExportContent;
        final String base64 = pendingExportBase64;
        pendingExportContent = null;
        pendingExportBase64 = null;
        pendingExportName = null;
        if (uri == null) {
            evaluate("window.__exportDone(false," + JSONObject.quote(name) + ","
                    + JSONObject.quote("已取消") + ");");
            return;
        }
        // Writing a multi-MB document on the UI thread can trigger an ANR,
        // especially when the target is a cloud provider.
        new Thread(() -> {
            boolean success = false;
            String error = null;
            byte[] bytes = new byte[0];
            if (base64 != null) {
                try {
                    bytes = Base64.decode(base64, Base64.DEFAULT);
                } catch (IllegalArgumentException failure) {
                    error = "导出内容编码错误";
                }
            } else if (content != null) {
                bytes = content.getBytes(StandardCharsets.UTF_8);
            }
            if (error == null && bytes.length == 0) {
                error = "导出内容为空（导出状态可能已丢失），请重试";
            }
            if (error == null) {
                try (OutputStream output = activity.getContentResolver().openOutputStream(uri, "wt")) {
                    if (output == null) {
                        error = "无法写入所选文件";
                    } else {
                        output.write(bytes);
                        success = true;
                    }
                } catch (Exception failure) {
                    error = failure.getClass().getSimpleName() + ": " + failure.getMessage();
                }
            }
            evaluate("window.__exportDone(" + success + ","
                    + JSONObject.quote(name) + ","
                    + (error == null ? "null" : JSONObject.quote(error)) + ");");
        }, "export").start();
    }

    // -- camera -----------------------------------------------------------
    @JavascriptInterface
    public void capturePhoto(String id) {
        pendingPhotoId = id;
        mainHandler.post(() -> ((MainActivity) activity).startCameraCapture(id));
    }

    String pendingPhotoId() {
        return pendingPhotoId;
    }

    void setPendingPhotoId(String id) {
        pendingPhotoId = id;
    }

    void finishPhoto(String id, String base64, String error) {
        evaluate("window.__photoDone(" + JSONObject.quote(id == null ? "" : id) + ","
                + (base64 == null ? "null" : JSONObject.quote(base64)) + ","
                + (error == null ? "null" : JSONObject.quote(error)) + ");");
        pendingPhotoId = null;
    }

    // -- system bar appearance --------------------------------------------
    @JavascriptInterface
    public void setDarkNavigationBar(boolean dark) {
        mainHandler.post(() -> {
            View decor = activity.getWindow().getDecorView();
            int flags = decor.getSystemUiVisibility();
            if (dark) {
                flags &= ~View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            } else {
                flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            }
            decor.setSystemUiVisibility(flags);
        });
    }

    // -- insets -----------------------------------------------------------
    void setInsets(int statusPhysicalPx, int bottomPhysicalPx) {
        float density = activity.getResources().getDisplayMetrics().density;
        statusInsetCss = Math.max(0, Math.round(statusPhysicalPx / Math.max(1f, density)));
        bottomInsetCss = Math.max(0, Math.round(bottomPhysicalPx / Math.max(1f, density)));
        reapplyInsets();
    }

    void reapplyInsets() {
        StringBuilder script = new StringBuilder();
        if (statusInsetCss > 0) {
            script.append("document.documentElement.style.setProperty('--status-inset','")
                    .append(statusInsetCss).append("px');");
        } else {
            // Leave it unset so the stylesheet's env(safe-area-inset-top)
            // fallback keeps working on devices that need cutout padding.
            script.append("document.documentElement.style.removeProperty('--status-inset');");
        }
        script.append("document.documentElement.style.setProperty('--nav-inset','")
                .append(bottomInsetCss).append("px');");
        evaluate(script.toString());
    }

    // -- small utilities ---------------------------------------------------
    @JavascriptInterface
    public boolean copy(String text) {
        try {
            ClipboardManager clipboard =
                    (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
            if (clipboard == null) {
                return false;
            }
            clipboard.setPrimaryClip(ClipData.newPlainText("EngHelper", text));
            return true;
        } catch (Exception error) {
            Log.w(TAG, "copy failed", error);
            return false;
        }
    }

    @JavascriptInterface
    public void toast(String message) {
        mainHandler.post(() -> Toast.makeText(activity, message, Toast.LENGTH_SHORT).show());
    }

    void shutdown() {
        executor.shutdownNow();
        PpOcrEngine engine = ocrEngine;
        ocrEngine = null;
        if (engine != null) {
            engine.close();
        }
    }

    private void evaluate(String script) {
        mainHandler.post(() -> {
            try {
                webView.evaluateJavascript(script, null);
            } catch (Exception error) {
                Log.w(TAG, "evaluate failed", error);
            }
        });
    }

    private static String readAll(InputStream input, long limit) throws Exception {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        byte[] buffer = new byte[16 * 1024];
        long total = 0;
        int read;
        while ((read = input.read(buffer)) != -1) {
            total += read;
            if (total > limit) {
                throw new IllegalStateException("内容超过大小限制（" + limit + " 字节）");
            }
            output.write(buffer, 0, read);
        }
        return output.toString(StandardCharsets.UTF_8.name());
    }
}
