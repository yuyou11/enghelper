"""Global Qt stylesheet for EngHelper."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

STYLESHEET = """
QWidget {
    font-family: "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", "PingFang SC", sans-serif;
    font-size: 10pt;
    color: #111827;
}
/* The main window is frameless and paints its own rounded background in
   paintEvent (see ui/frameless.py); dialogs keep the system decoration. */
QDialog { background: #f5f6f8; }
QMainWindow { background: transparent; }
QStackedWidget#mainBody { background: transparent; }
/* Browser-style tabs: the selected tab is a pill inside the capsule, so the
   pane starts exactly at the tab row's bottom edge.  It must not overlap the
   row: an opaque page (settings) would otherwise paint over the chrome band
   and make the title row look shorter while settings are open. */
QTabWidget::pane {
    border: none;
    background: transparent;
    top: 0px;
}
QTabBar { background: transparent; padding-top: 1px; }
/* Every tab reserves the same 1px frame (transparent when unused) so the
   title row's height never depends on which tab is current, including the
   hidden settings page.  The selected pill is painted by TitleTabBar
   (ui/titlebar.py) so it can slide, and all tabs share one padding so the
   tab geometry stays put while it moves. */
QTabBar::tab {
    background: transparent;
    border: 1px solid transparent;
    padding: 5px 16px;
    margin: 6px 2px;
    border-radius: 16px;
    font-size: 10.5pt;
}
QTabBar::tab:hover { background: rgba(255, 255, 255, 0.62); }
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #ffffff;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: #bfdbfe;
    selection-color: #111827;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #2563eb;
}
QComboBox::drop-down { border: none; width: 20px; }
QComboBox QAbstractItemView {
    background: #ffffff;
    border: 1px solid #d1d5db;
    selection-background-color: #eff6ff;
    selection-color: #111827;
    outline: none;
}
QPushButton {
    background: #ffffff;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    padding: 6px 14px;
}
QPushButton:hover { background: #f9fafb; }
QPushButton:disabled { color: #9ca3af; }
QCheckBox { spacing: 6px; }
QTableWidget {
    background: #ffffff;
    alternate-background-color: #fafbfc;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    gridline-color: #f3f4f6;
}
QTableWidget::item { padding: 2px 6px; }
QTableWidget::item:selected { background: #eff6ff; color: #111827; }
QHeaderView::section {
    background: #f9fafb;
    border: none;
    border-bottom: 1px solid #e5e7eb;
    padding: 6px 8px;
    color: #6b7280;
    font-weight: 600;
}
QListWidget {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
}
QGroupBox {
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    background: #ffffff;
    margin-top: 12px;
    padding-top: 12px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: #374151;
}
QStatusBar {
    background: transparent;
    border-top: 1px solid #e5e7eb;
    color: #6b7280;
}
QStatusBar QLabel { color: #6b7280; }
QMenuBar { background: #ffffff; border-bottom: 1px solid #e5e7eb; }
QMenuBar::item { padding: 5px 10px; background: transparent; }
QMenuBar::item:selected { background: #eff6ff; border-radius: 4px; }
QMenu {
    background: #ffffff;
    border: 1px solid #e5e7eb;
    padding: 4px;
}
QMenu::item { padding: 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: #eff6ff; }
QProgressBar {
    background: #e5e7eb;
    border: none;
    border-radius: 4px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk { background: #2563eb; border-radius: 4px; }
QSplitter::handle { background: transparent; }
QToolTip {
    background: #111827;
    color: #f9fafb;
    border: none;
    padding: 5px 8px;
}
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #d1d5db; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #9ca3af; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #d1d5db; border-radius: 4px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QTabBar::close-button { image: none; }
QAbstractScrollArea::corner { background: transparent; }
QDialogButtonBox QPushButton { min-width: 74px; }
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
