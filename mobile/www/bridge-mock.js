/* Desktop-browser preview shim. Android uses the real WebBridge via addJavascriptInterface. */
(function () {
  if (window.Bridge) return;
  if (!/^https?:$/.test(location.protocol)) return;

  function downloadBlob(name, blob) {
    var link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = name;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 2000);
  }

  window.Bridge = {
    platform: "web",

    appVersion: function () {
      return "开发预览";
    },

    readAsset: function (path) {
      return fetch(path).then(function (response) {
        if (!response.ok) throw new Error("资源不存在：" + path);
        return response.text();
      });
    },

    readAssetBase64: function (path) {
      return fetch(path).then(function (response) {
        if (!response.ok) throw new Error("资源不存在：" + path);
        return response.arrayBuffer();
      }).then(function (buffer) {
        var bytes = new Uint8Array(buffer);
        var binary = "";
        var chunk = 0x8000;
        for (var index = 0; index < bytes.length; index += chunk) {
          binary += String.fromCharCode.apply(null, bytes.subarray(index, index + chunk));
        }
        return btoa(binary);
      });
    },

    loadData: function () {
      return Promise.resolve(localStorage.getItem("enghelper.data") || "");
    },

    saveData: function (json) {
      localStorage.setItem("enghelper.data", json);
      return Promise.resolve(true);
    },

    loadAux: function (name) {
      return Promise.resolve(localStorage.getItem("enghelper.aux." + name) || "");
    },

    saveAux: function (name, json) {
      localStorage.setItem("enghelper.aux." + name, json);
      return Promise.resolve(true);
    },

    resetData: function () {
      localStorage.removeItem("enghelper.data");
      var keys = [];
      for (var index = 0; index < localStorage.length; index += 1) {
        var key = localStorage.key(index);
        if (key && key.indexOf("enghelper.aux.") === 0) keys.push(key);
      }
      keys.forEach(function (key) { localStorage.removeItem(key); });
      return Promise.resolve(true);
    },

    restoreBackup: function () {
      return Promise.resolve(false);
    },

    httpRequestAsync: function (id, method, url, headersJson, body) {
      var headers = {};
      try { headers = JSON.parse(headersJson || "{}"); } catch (error) { headers = {}; }
      fetch(url, {
        method: method,
        headers: headers,
        body: (method === "GET" || method === "HEAD") ? undefined : (body || undefined),
      }).then(function (response) {
        return response.text().then(function (text) {
          window.__httpDone(id, response.status, text, null);
        });
      }).catch(function (error) {
        window.__httpDone(id, 0, "", String(error.message || error));
      });
    },

    exportFile: function (name, mime, content) {
      downloadBlob(name, new Blob([content], { type: mime }));
      window.__exportDone(true, name, null);
    },

    exportFileBase64: function (name, mime, base64) {
      var binary = atob(base64 || "");
      var bytes = new Uint8Array(binary.length);
      for (var index = 0; index < binary.length; index += 1) {
        bytes[index] = binary.charCodeAt(index);
      }
      downloadBlob(name, new Blob([bytes], { type: mime }));
      window.__exportDone(true, name, null);
    },

    capturePhoto: function (id) {
      window.__photoDone(id, null, "浏览器预览不支持拍照，请改用「相册选图」");
    },

    copy: function (text) {
      if (navigator.clipboard) navigator.clipboard.writeText(text).catch(function () {});
      return true;
    },

    ocrRecognizeAsync: function (id, base64) {
      var words = ["benefit", "curious", "delicate", "enormous", "abandon"];
      setTimeout(function () {
        window.__ocrDone(id, JSON.stringify({
          engine: "PP-OCRv6_tiny",
          lines: words.map(function (word) {
            return { text: word, score: 0.99 };
          }),
        }), null);
      }, 120);
    },

    toast: function (message) {
      console.log("[native toast]", message);
    },

    setDarkNavigationBar: function () {
      /* browser preview has no system bars */
    },
  };
})();
