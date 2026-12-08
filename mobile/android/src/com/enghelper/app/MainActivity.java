package com.enghelper.app;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.MediaStore;
import android.util.Base64;
import android.util.Log;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;

public class MainActivity extends Activity {
    static final int REQ_FILE = 1001;
    static final int REQ_CAMERA = 1002;
    static final int REQ_EXPORT = 1003;

    private WebView webView;
    private WebBridge bridge;
    private ValueCallback<Uri[]> fileCallback;
    private Uri cameraUri;
    private String cameraCallbackId;
    // System-bar insets in physical pixels, refreshed by the decor listener.
    private int systemBarTopPx;
    private int systemBarBottomPx;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState != null) {
            cameraCallbackId = savedInstanceState.getString("pending_camera_id");
            String uriText = savedInstanceState.getString("pending_camera_uri");
            if (uriText != null) cameraUri = Uri.parse(uriText);
        }

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        webView.setBackgroundColor(Color.WHITE);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView view, String url) {
                if (bridge != null) {
                    // Recompute: the first layout may have happened before the
                    // page was ready to receive CSS variables.
                    scheduleInsetsSync();
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
                // The renderer died (usually OOM).  Rebuild the page instead of
                // leaving a blank WebView that silently ignores every call.
                if (bridge != null) bridge.toast("页面异常退出，正在恢复…");
                runOnUiThread(() -> recreate());
                return true;
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, android.webkit.WebResourceRequest request) {
                android.net.Uri uri = request.getUrl();
                String scheme = uri.getScheme() == null ? "" : uri.getScheme();
                if (scheme.startsWith("http")) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, uri));
                    } catch (Exception ignored) {
                        // no browser available
                    }
                    return true;
                }
                return false;
            }
        });
        webView.setWebChromeClient(new ChromeClient());
        // Remote debugging is a development feature: never enable it in a
        // release APK, otherwise anyone with adb can inspect app data.
        boolean debuggable = (getApplicationInfo().flags
                & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0;
        WebView.setWebContentsDebuggingEnabled(debuggable);

        bridge = new WebBridge(this, webView);
        if (cameraCallbackId != null) bridge.setPendingPhotoId(cameraCallbackId);
        webView.addJavascriptInterface(bridge, "Bridge");

        setContentView(webView);
        styleSystemBars();
        webView.loadUrl("file:///android_asset/index.html");
        runOcrDebugIfRequested();
    }

    /** Debug hook: adb shell am start ... --es ocr_test_path /sdcard/ocr.jpg */
    private void runOcrDebugIfRequested() {
        String path = getIntent() == null ? null : getIntent().getStringExtra("ocr_test_path");
        if (path == null || path.isEmpty()) {
            return;
        }
        new Thread(() -> {
            try {
                Bitmap bitmap = BitmapFactory.decodeFile(path);
                if (bitmap == null) {
                    Log.e("EngHelperOcr", "cannot decode " + path);
                    return;
                }
                PpOcrEngine engine = new PpOcrEngine(this);
                Log.i("EngHelperOcr", "RESULT " + engine.recognize(bitmap));
                bitmap.recycle();
            } catch (Throwable failure) {
                Log.e("EngHelperOcr", "debug OCR failed", failure);
            }
        }, "ocr-debug").start();
    }

    private void styleSystemBars() {
        Window window = getWindow();
        window.setStatusBarColor(Color.WHITE);
        // Let the WebView paint behind the navigation bar so the tab bar and
        // the system bar are one continuous surface instead of two strips.
        window.setNavigationBarColor(Color.TRANSPARENT);
        window.setNavigationBarDividerColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            window.setNavigationBarContrastEnforced(false);
            window.setStatusBarContrastEnforced(false);
        }
        View decor = window.getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
                        | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR
        );
        decor.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                // statusBars | displayCutout -> the taller of the two, so a
                // camera cutout is reserved even when it pokes below the bar.
                systemBarTopPx = insets.getInsets(
                        WindowInsets.Type.statusBars() | WindowInsets.Type.displayCutout()).top;
                systemBarBottomPx =
                        insets.getInsetsIgnoringVisibility(WindowInsets.Type.navigationBars()).bottom;
            } else {
                systemBarTopPx = insets.getSystemWindowInsetTop();
                systemBarBottomPx = insets.getSystemWindowInsetBottom();
                // API 29 folds the IME into this inset; with adjustResize the
                // keyboard is already handled, so a very large value means
                // "keyboard open", not a navigation bar.
                int screenHeight = getResources().getDisplayMetrics().heightPixels;
                if (systemBarBottomPx > screenHeight / 5) {
                    systemBarBottomPx = 0;
                }
            }
            scheduleInsetsSync();
            return insets;
        });
        decor.addOnLayoutChangeListener((view, left, top, right, bottom,
                                         oldLeft, oldTop, oldRight, oldBottom) ->
                scheduleInsetsSync());
        decor.requestApplyInsets();
    }

    /** Recompute the insets after the next layout pass (positions must be final). */
    private void scheduleInsetsSync() {
        if (webView == null) {
            return;
        }
        webView.post(this::syncInsetsToPage);
    }

    /**
     * Tell the page how much space the system bars take.
     *
     * <p>Normally the window is laid out below the status bar and the page needs
     * no top padding.  Some ROMs (MIUI/HyperOS, and the HarmonyOS compatibility
     * runtime) place the window edge-to-edge regardless of the app's flags, so
     * the WebView starts at y=0 and its top row ends up under the clock and
     * battery icons.  Comparing the WebView's screen position with the visible
     * display frame separates "already below the bar" (difference 0) from
     * "drawn underneath it" (difference = bar height).
     */
    private void syncInsetsToPage() {
        if (webView == null || bridge == null) {
            return;
        }
        int[] location = new int[2];
        webView.getLocationOnScreen(location);
        Rect visible = new Rect();
        webView.getWindowVisibleDisplayFrame(visible);
        int statusInset = Math.max(0, systemBarTopPx - location[1]);
        // The visible frame excludes the status bar even when WindowInsets lie;
        // take whichever measurement shows the larger intrusion.
        statusInset = Math.max(statusInset, Math.max(0, visible.top - location[1]));
        Log.i("EngHelperInsets", "statusBar=" + systemBarTopPx + "px webviewTop=" + location[1]
                + "px visibleTop=" + visible.top + "px -> top=" + statusInset
                + "px bottom=" + systemBarBottomPx + "px");
        bridge.setInsets(statusInset, systemBarBottomPx);
    }

    private final class ChromeClient extends WebChromeClient {
        @Override
        public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
            if (fileCallback != null) {
                fileCallback.onReceiveValue(null);
            }
            fileCallback = callback;
            Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            String type = "*/*";
            String[] types = params.getAcceptTypes();
            outer:
            for (String rawType : types == null ? new String[0] : types) {
                if (rawType == null) continue;
                for (String part : rawType.split(",")) {
                    part = part.trim();
                    if (part.isEmpty()) continue;
                    if (part.toLowerCase().contains("json")) {
                        type = "*/*";
                        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                                "application/json", "text/plain", "application/octet-stream"});
                        break outer;
                    }
                    if (part.startsWith(".")) continue; // extension filters need a real MIME type
                    if (part.contains("/")) {
                        type = part;
                        break outer;
                    }
                }
            }
            intent.setType(type);
            if (params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
            }
            try {
                startActivityForResult(Intent.createChooser(intent, "选择文件"), REQ_FILE);
            } catch (Exception error) {
                fileCallback.onReceiveValue(null);
                fileCallback = null;
                return false;
            }
            return true;
        }
    }

    void startCameraCapture(String callbackId) {
        cameraCallbackId = callbackId;
        ContentValues values = new ContentValues();
        values.put(MediaStore.Images.Media.DISPLAY_NAME, "enghelper_" + System.currentTimeMillis() + ".jpg");
        values.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
        values.put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/EngHelper");
        Uri uri;
        try {
            uri = getContentResolver().insert(
                    MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY), values);
        } catch (Exception error) {
            cameraCallbackId = null;
            bridge.finishPhoto(callbackId, null,
                    "无法创建临时照片文件：" + error.getClass().getSimpleName());
            return;
        }
        if (uri == null) {
            cameraCallbackId = null;
            bridge.finishPhoto(callbackId, null, "无法创建临时照片文件");
            return;
        }
        Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        intent.putExtra(MediaStore.EXTRA_OUTPUT, uri);
        intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        cameraUri = uri;
        try {
            startActivityForResult(intent, REQ_CAMERA);
        } catch (Exception error) {
            cameraUri = null;
            bridge.finishPhoto(callbackId, null, "无法打开相机：" + error.getClass().getSimpleName());
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_FILE) {
            if (fileCallback == null) {
                return;
            }
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int count = data.getClipData().getItemCount();
                    results = new Uri[count];
                    for (int i = 0; i < count; i++) {
                        results[i] = data.getClipData().getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            fileCallback.onReceiveValue(results);
            fileCallback = null;
            return;
        }
        if (requestCode == REQ_CAMERA) {
            handleCameraResult(resultCode == RESULT_OK, cameraUri);
            cameraUri = null;
            return;
        }
        if (requestCode == REQ_EXPORT) {
            bridge.finishExport(resultCode == RESULT_OK ? data : null);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    private void handleCameraResult(boolean ok, Uri uri) {
        String callbackId = cameraCallbackId != null ? cameraCallbackId : bridge.pendingPhotoId();
        cameraCallbackId = null;
        if (!ok || uri == null) {
            bridge.finishPhoto(callbackId, null, "已取消拍照");
            cleanupCameraUri(uri);
            return;
        }
        // Decode / rotate / compress off the UI thread: a 3000px photo can
        // allocate tens of MB and an OOM must not take the activity down.
        new Thread(() -> {
            Bitmap bitmap = null;
            Bitmap rotated = null;
            Bitmap scaled = null;
            try {
                bitmap = decodeSampled(uri, 3000);
                if (bitmap == null) {
                    bridge.finishPhoto(callbackId, null, "照片解码失败");
                    return;
                }
                rotated = applyExifRotation(bitmap, uri);
                scaled = scaleDown(rotated, 2200);
                ByteArrayOutputStream output = new ByteArrayOutputStream();
                scaled.compress(Bitmap.CompressFormat.JPEG, 85, output);
                String base64 = Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP);
                bridge.finishPhoto(callbackId, base64, null);
            } catch (Throwable error) {
                bridge.finishPhoto(callbackId, null,
                        "读取照片失败：" + error.getClass().getSimpleName());
            } finally {
                if (scaled != null && scaled != rotated && scaled != bitmap && !scaled.isRecycled()) {
                    scaled.recycle();
                }
                if (rotated != null && rotated != bitmap && !rotated.isRecycled()) {
                    rotated.recycle();
                }
                if (bitmap != null && !bitmap.isRecycled()) {
                    bitmap.recycle();
                }
                cleanupCameraUri(uri);
            }
        }, "camera-result").start();
    }

    /** The capture file is only a hand-off buffer; do not leave it in the gallery. */
    private void cleanupCameraUri(Uri uri) {
        if (uri == null) return;
        try {
            getContentResolver().delete(uri, null, null);
        } catch (Exception ignored) {
            // Provider may already have removed it.
        }
    }

    private Bitmap applyExifRotation(Bitmap bitmap, Uri uri) {
        try (InputStream input = getContentResolver().openInputStream(uri)) {
            ExifInterface exif = new ExifInterface(input);
            int orientation = exif.getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
            Matrix matrix = new Matrix();
            switch (orientation) {
                case ExifInterface.ORIENTATION_ROTATE_90: matrix.postRotate(90); break;
                case ExifInterface.ORIENTATION_ROTATE_180: matrix.postRotate(180); break;
                case ExifInterface.ORIENTATION_ROTATE_270: matrix.postRotate(270); break;
                case ExifInterface.ORIENTATION_FLIP_HORIZONTAL: matrix.postScale(-1, 1); break;
                case ExifInterface.ORIENTATION_FLIP_VERTICAL: matrix.postScale(1, -1); break;
                default: return bitmap;
            }
            return Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, true);
        } catch (Exception error) {
            return bitmap;
        }
    }

    private Bitmap decodeSampled(Uri uri, int targetMax) {
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            try (InputStream input = getContentResolver().openInputStream(uri)) {
                BitmapFactory.decodeStream(input, null, bounds);
            }
            int longest = Math.max(bounds.outWidth, bounds.outHeight);
            int sample = 1;
            while (longest / sample > targetMax) {
                sample *= 2;
            }
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inSampleSize = sample;
            try (InputStream input = getContentResolver().openInputStream(uri)) {
                return BitmapFactory.decodeStream(input, null, options);
            }
        } catch (Exception error) {
            return null;
        }
    }

    private static Bitmap scaleDown(Bitmap source, int maxSide) {
        int width = source.getWidth();
        int height = source.getHeight();
        int longest = Math.max(width, height);
        if (longest <= maxSide) {
            return source;
        }
        float ratio = maxSide / (float) longest;
        return Bitmap.createScaledBitmap(source, Math.round(width * ratio), Math.round(height * ratio), true);
    }

    @Override
    public void onBackPressed() {
        webView.evaluateJavascript(
                "(function(){try{return !!(window.__handleBack && window.__handleBack());}catch(e){return false;}})()",
                value -> {
                    if ("null".equals(value)) {
                        // The page is not ready yet; treat this press as a no-op
                        // instead of closing the app.
                        return;
                    }
                    if (!"true".equals(value)) {
                        if (webView.canGoBack()) {
                            webView.goBack();
                        } else {
                            finish();
                        }
                    }
                });
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (cameraCallbackId != null) {
            outState.putString("pending_camera_id", cameraCallbackId);
        }
        if (cameraUri != null) {
            outState.putString("pending_camera_uri", cameraUri.toString());
        }
    }

    @Override
    protected void onDestroy() {
        if (fileCallback != null) {
            fileCallback.onReceiveValue(null);
            fileCallback = null;
        }
        if (bridge != null) {
            bridge.shutdown();
        }
        if (webView != null) {
            try {
                webView.stopLoading();
                webView.loadUrl("about:blank");
                webView.removeJavascriptInterface("Bridge");
                webView.setWebChromeClient(null);
                webView.setWebViewClient(null);
            } catch (Exception ignored) {
                // best effort
            }
            webView.destroy();
        }
        super.onDestroy();
    }
}
