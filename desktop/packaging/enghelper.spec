%global debug_package %{nil}
# Set by build_rpm.sh when data/phrases/*.json has been generated.  The phrase
# index is an optional optimisation: without it OCR still works, it just has
# no collocation candidates.
%{!?with_phrases:%define with_phrases 0}

Name:           enghelper
Version:        1.1.3
Release:        1%{?dist}
Summary:        Offline-first English study helper with AI translation and handwriting OCR
License:        MIT
URL:            https://example.invalid/enghelper
Source0:        %{name}-%{version}.tar.zst
BuildArch:      x86_64

BuildRequires:  cmake
BuildRequires:  gcc-c++
BuildRequires:  extra-cmake-modules
BuildRequires:  kf6-kwindowsystem-devel
BuildRequires:  qt6-qtbase-devel

Requires:       python3-pyqt6
Requires:       kf6-kwindowsystem
Requires:       python3-requests
Requires:       python3-pillow
Requires:       python3-numpy
Recommends:     python3-onnxruntime

%description
EngHelper is a PyQt6 desktop study tool for English learners:

 * 770k-entry offline ECDICT lookup with lemma fallback and Chinese reverse
   lookup,
 * AI sentence translation (DeepSeek / OpenCode Go / any OpenAI-compatible
   endpoint),
 * handwriting OCR that turns photos into wordbooks (local PP-OCRv6 or Baidu
   cloud OCR),
 * personal wordbooks with import/export and optional account sync.

The main window is client-side decorated: the tab row doubles as the title bar,
KWin draws the drop shadow through org_kde_kwin_shadow.

%prep
%autosetup -n %{name}-%{version}

%build
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --parallel

%install
rm -rf %{buildroot}
install -d %{buildroot}%{_bindir}
install -d %{buildroot}%{_prefix}/lib/enghelper
install -d %{buildroot}%{_libdir}
install -d %{buildroot}%{_datadir}/applications
install -d %{buildroot}%{_datadir}/icons/hicolor/256x256/apps
install -d %{buildroot}%{_datadir}/enghelper/ocr/ppocr
install -d %{buildroot}%{_mandir}/man1

install -m 0755 packaging/enghelper %{buildroot}%{_bindir}/enghelper
install -m 0644 main.py %{buildroot}%{_prefix}/lib/enghelper/main.py
cp -a enghelper %{buildroot}%{_prefix}/lib/enghelper/enghelper
find %{buildroot}%{_prefix}/lib/enghelper -type d -name __pycache__ -prune -exec rm -rf {} +
find %{buildroot}%{_prefix}/lib/enghelper -type f -name '*.pyc' -delete

rm -f %{buildroot}%{_prefix}/lib/enghelper/enghelper/native/libenghelperkwin.so
rmdir %{buildroot}%{_prefix}/lib/enghelper/enghelper/native 2>/dev/null || :
install -m 0755 native/build/libenghelperkwin.so %{buildroot}%{_libdir}/libenghelperkwin.so

install -m 0644 packaging/enghelper.desktop %{buildroot}%{_datadir}/applications/enghelper.desktop
install -m 0644 enghelper/ui/enghelper.png %{buildroot}%{_datadir}/icons/hicolor/256x256/apps/enghelper.png
gzip -9 -n -c packaging/enghelper.1 > %{buildroot}%{_mandir}/man1/enghelper.1.gz

install -m 0644 data/ecdict.db %{buildroot}%{_datadir}/enghelper/ecdict.db
install -m 0644 data/fuzzy.bin %{buildroot}%{_datadir}/enghelper/fuzzy.bin
install -m 0644 data/ocr/ppocr/det.onnx data/ocr/ppocr/rec.onnx \
    data/ocr/ppocr/ppocr_keys.txt data/ocr/ppocr/meta.json \
    %{buildroot}%{_datadir}/enghelper/ocr/ppocr/
%if %{with_phrases}
install -d %{buildroot}%{_datadir}/enghelper/phrases
install -m 0644 data/phrases/phrases.json data/phrases/lemmas.json \
    %{buildroot}%{_datadir}/enghelper/phrases/
%endif

%post
/usr/bin/gtk-update-icon-cache -q -t -f %{_datadir}/icons/hicolor 2>/dev/null || :
/usr/bin/update-desktop-database -q %{_datadir}/applications 2>/dev/null || :

%postun
/usr/bin/gtk-update-icon-cache -q -t -f %{_datadir}/icons/hicolor 2>/dev/null || :
/usr/bin/update-desktop-database -q %{_datadir}/applications 2>/dev/null || :

%files
%{_bindir}/enghelper
%{_prefix}/lib/enghelper
%{_libdir}/libenghelperkwin.so
%{_datadir}/applications/enghelper.desktop
%{_datadir}/icons/hicolor/256x256/apps/enghelper.png
%{_mandir}/man1/enghelper.1.gz
%{_datadir}/enghelper/ecdict.db
%{_datadir}/enghelper/fuzzy.bin
%{_datadir}/enghelper/ocr/ppocr
%if %{with_phrases}
%{_datadir}/enghelper/phrases
%endif

%changelog
* Tue Dec 15 2026 EngHelper <enghelper@example.invalid> - 1.1.3-1
- 帮助/关于页新增 ICP 备案信息（浙ICP备2026111970号）
* Sat Dec 05 2026 EngHelper <enghelper@example.invalid> - 1.1.2-1
- 桌面端支持错拼模糊查找
* Fri Dec 04 2026 EngHelper <enghelper@example.invalid> - 1.1.1-1
- 桌面端 OCR 词组识别
* Thu Dec 03 2026 EngHelper <enghelper@example.invalid> - 1.1.0-1
- 打卡日历显示「全部记住」的绿色标记
* Wed Dec 02 2026 EngHelper <enghelper@example.invalid> - 1.0.11-1
- 打卡日历的今天标记跟随手机在 04:00 切换
* Tue Dec 01 2026 EngHelper <enghelper@example.invalid> - 1.0.10-1
- Sync endpoint moved to https://api.stushark.cn; the apex now serves the website
- Public TLS for stushark.cn/www via Let's Encrypt (TLS-ALPN), private CA for the API
- nginx terminates TLS on 443 and proxies the API to 127.0.0.1:8787
- Legacy clients keep working by IP against the old certificate
* Sat Nov 28 2026 EngHelper <enghelper@example.invalid> - 1.0.8-1
- New application icon: a rectangular book with a capital E, drawn with an
  extruded page block (front board + straight side faces + page edges)
- Icon regenerated at 16-1024 px for the desktop package and the launchers
* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.7-1
- The selected-tab pill slides between tabs (180 ms, ease-out) while the
  pane still switches immediately
- Selection no longer changes tab padding or weight, so the tab row never
  shifts while the pill travels
- The pill and its tab highlight stay in place while the settings page is
  open and come back unchanged when settings close

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.6-1
- Fix the title row shrinking when the settings page opens: the tab bar keeps
  its 45 px height and the settings header no longer covers the chrome band
- Painted-shadow fallback: the chrome band no longer runs 18 px past the tab row
- New UI test pins the title-row geometry across settings open / back

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.5-1
- Account page shows the mobile check-in calendar (read-only, synced via the
  cloud account; the desktop has no check-in action)

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.4-1
- Settings keep the title row (avatar, capsule tabs, window buttons) so the
  window stays draggable and the rounded corners remain visible
- Settings sections scroll instead of squashing or clipping their widgets
- Long descriptive labels wrap on narrow windows

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.3-1
- Drop the hover tooltips on the settings and window buttons

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.2-1
- Capsule-style tab row with an account avatar badge (app icon when signed out)
- The whole title row drags the window (tab labels, empty strip, corner gaps)
- Fix HiDPI rendering of the app-icon badge

* Thu Nov 26 2026 EngHelper <enghelper@example.invalid> - 1.0.1-1
- Client-side decorated main window: KWin-rendered shadow, 10 px rounded
  corners, Breeze-style window buttons.  KWindowShadow shim in C++.
