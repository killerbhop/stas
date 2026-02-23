# app_route_map_pretty.py
# PyQt5 + PyQtWebEngine + Leaflet + Nominatim + OSRM
# Красивый интерфейс (QSS), логика маршрута и сохранения PNG не менялась.

import os
import sys
import json
import time
from datetime import datetime
from dataclasses import dataclass
from typing import List, Optional, Tuple

import requests
from PyQt5.QtCore import Qt, QTimer, QObject, QThread, pyqtSignal
from PyQt5.QtGui import QFont, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QFormLayout, QLineEdit, QPushButton, QListWidget,
    QListWidgetItem, QSpinBox, QDoubleSpinBox, QCheckBox,
    QLabel, QTableWidget, QTableWidgetItem, QMessageBox, QSplitter,
    QFrame
)
from PyQt5.QtWebEngineWidgets import QWebEngineView


# ----------------------------
# Style (UI only)
# ----------------------------
APP_STYLE = """
* { font-family: Inter, Arial; font-size: 13px; }
QMainWindow { background: #0b1220; }

QFrame#HeaderBar {
  background: rgba(255,255,255,0.04);
  border: 1px solid rgba(255,255,255,0.08);
  border-radius: 16px;
}
QLabel#TitleLabel { color: white; font-size: 16px; font-weight: 800; }
QLabel#SubTitleLabel { color: rgba(255,255,255,0.70); }

QGroupBox {
  border: 1px solid rgba(255,255,255,0.10);
  border-radius: 14px;
  margin-top: 14px;
  background: rgba(255,255,255,0.03);
}
QGroupBox::title {
  subcontrol-origin: margin;
  left: 12px;
  padding: 0 8px;
  color: rgba(255,255,255,0.88);
  font-weight: 650;
}

QLabel { color: rgba(255,255,255,0.86); }

QLineEdit, QSpinBox, QDoubleSpinBox, QListWidget, QTableWidget {
  background: rgba(255,255,255,0.06);
  border: 1px solid rgba(255,255,255,0.10);
  border-radius: 10px;
  padding: 8px 10px;
  color: rgba(255,255,255,0.92);
  selection-background-color: rgba(99,102,241,0.35);
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
  border: 1px solid rgba(99,102,241,0.85);
  background: rgba(255,255,255,0.08);
}

QPushButton {
  border: 1px solid rgba(255,255,255,0.12);
  background: rgba(255,255,255,0.08);
  color: rgba(255,255,255,0.92);
  border-radius: 12px;
  padding: 9px 12px;
  font-weight: 650;
}
QPushButton:hover { background: rgba(255,255,255,0.12); }
QPushButton:pressed { background: rgba(255,255,255,0.06); }
QPushButton:disabled { color: rgba(255,255,255,0.30); background: rgba(255,255,255,0.04); border-color: rgba(255,255,255,0.06); }

QPushButton#PrimaryButton {
  background: rgba(99,102,241,0.88);
  border: 1px solid rgba(99,102,241,0.98);
}
QPushButton#PrimaryButton:hover { background: rgba(99,102,241,0.98); }

QPushButton#DangerButton {
  background: rgba(239,68,68,0.80);
  border: 1px solid rgba(239,68,68,0.92);
}
QPushButton#DangerButton:hover { background: rgba(239,68,68,0.92); }

QCheckBox { color: rgba(255,255,255,0.85); spacing: 8px; }
QCheckBox::indicator {
  width: 18px; height: 18px;
  border-radius: 6px;
  border: 1px solid rgba(255,255,255,0.18);
  background: rgba(255,255,255,0.05);
}
QCheckBox::indicator:checked {
  background: rgba(99,102,241,0.90);
  border: 1px solid rgba(99,102,241,1.0);
}

QHeaderView::section {
  background: rgba(255,255,255,0.05);
  color: rgba(255,255,255,0.80);
  padding: 8px;
  border: none;
}

QTableWidget {
  gridline-color: rgba(255,255,255,0.08);
}
QTableWidget::item { padding: 6px; }
QTableWidget::item:selected { background: rgba(99,102,241,0.30); }

QScrollBar:vertical {
  background: transparent;
  width: 12px;
  margin: 6px;
}
QScrollBar::handle:vertical {
  background: rgba(255,255,255,0.18);
  border-radius: 6px;
  min-height: 30px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }

QSplitter::handle {
  background: rgba(255,255,255,0.06);
  width: 1px;
}
"""


# ----------------------------
# Data
# ----------------------------
@dataclass
class RouteSegment:
    idx: int
    origin: str
    destination: str
    km: float
    hours: float
    note: str = ""


# ----------------------------
# Worker (runs requests off the UI thread)
# ----------------------------
class RouteWorker(QObject):
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, addresses: List[str], avg_speed_kmh: float):
        super().__init__()
        self.addresses = addresses
        self.avg_speed_kmh = avg_speed_kmh

    def run(self):
        try:
            coords = self._geocode_all(self.addresses)  # [(lon, lat), ...]
            route = self._osrm_route(coords)
            payload = self._build_payload(self.addresses, coords, route)
            self.finished.emit(payload)
        except Exception as e:
            self.error.emit(str(e))

    def _geocode_one(self, query: str) -> Tuple[float, float]:
        url = "https://nominatim.openstreetmap.org/search"
        params = {"q": query, "format": "json", "limit": 1}
        headers = {"User-Agent": "SubkastoreRouteApp/1.0 (learning project)"}
        r = requests.get(url, params=params, headers=headers, timeout=20)
        r.raise_for_status()
        data = r.json()
        if not data:
            raise RuntimeError(f"Не найдено по адресу: {query}")
        lon = float(data[0]["lon"])
        lat = float(data[0]["lat"])
        return lon, lat

    def _geocode_all(self, addresses: List[str]) -> List[Tuple[float, float]]:
        coords = []
        for i, a in enumerate(addresses):
            if i > 0:
                time.sleep(1.0)  # "вежливо" к Nominatim
            coords.append(self._geocode_one(a))
        return coords

    def _osrm_route(self, coords: List[Tuple[float, float]]) -> dict:
        coord_str = ";".join([f"{lon},{lat}" for lon, lat in coords])
        url = f"https://router.project-osrm.org/route/v1/driving/{coord_str}"
        params = {"overview": "full", "geometries": "geojson", "steps": "false"}
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        data = r.json()
        if data.get("code") != "Ok":
            raise RuntimeError(f"OSRM вернул ошибку: {data}")
        return data

    def _build_payload(self, addresses, coords, osrm_json) -> dict:
        route0 = osrm_json["routes"][0]
        total_m = float(route0["distance"])
        total_s = float(route0["duration"])

        total_km = total_m / 1000.0
        total_h = total_s / 3600.0

        geometry = route0["geometry"]  # geojson LineString

        segments: List[RouteSegment] = []
        if len(addresses) >= 2:
            per = total_km / (len(addresses) - 1)
            per_h = total_h / (len(addresses) - 1)
            for i in range(len(addresses) - 1):
                segments.append(RouteSegment(
                    idx=i + 1,
                    origin=addresses[i],
                    destination=addresses[i + 1],
                    km=per,
                    hours=per_h,
                    note="OSRM (оценочно по сегментам)"
                ))

        lons = [c[0] for c in coords]
        lats = [c[1] for c in coords]
        center = (sum(lats) / len(lats), sum(lons) / len(lons))  # (lat, lon)

        return {
            "center": {"lat": center[0], "lon": center[1]},
            "coords": [{"lon": c[0], "lat": c[1]} for c in coords],
            "geometry": geometry,
            "stats": {"total_km": total_km, "total_h": total_h},
            "segments": [s.__dict__ for s in segments],
        }


# ----------------------------
# Map HTML (Leaflet)
# ----------------------------
LEAFLET_HTML_TEMPLATE = r"""
<!doctype html>
<html>
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Route Map</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <style>
    html, body { height: 100%; margin: 0; background: #0b1220; }
    #map { height: 100%; width: 100%; }
    .leaflet-control-zoom a { background: rgba(255,255,255,0.9); }
  </style>
</head>
<body>
<div id="map"></div>
<script>
  const map = L.map('map', { zoomControl: true });
  const tiles = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '&copy; OpenStreetMap contributors'
  });
  tiles.addTo(map);

  let routeLayer = null;
  let markers = [];

  function clearAll() {
    if (routeLayer) { map.removeLayer(routeLayer); routeLayer = null; }
    markers.forEach(m => map.removeLayer(m));
    markers = [];
  }

  window.setRoute = function(payload) {
    clearAll();

    const center = [payload.center.lat, payload.center.lon];
    map.setView(center, 6);

    payload.coords.forEach((p, idx) => {
      const m = L.marker([p.lat, p.lon]).addTo(map);
      m.bindPopup("Точка " + (idx+1));
      markers.push(m);
    });

    routeLayer = L.geoJSON(payload.geometry, {
      style: { weight: 5, opacity: 0.9 }
    }).addTo(map);

    const bounds = routeLayer.getBounds();
    if (bounds && bounds.isValid()) {
      map.fitBounds(bounds.pad(0.15));
    }

    return true;
  }
</script>
</body>
</html>
"""


# ----------------------------
# Main UI
# ----------------------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Маршруты фур — импорт фруктов (красивый UI)")
        self.resize(1320, 780)

        self._last_payload: Optional[dict] = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[RouteWorker] = None

        root = QWidget()
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(16, 14, 16, 16)
        main_layout.setSpacing(12)

        # Header
        header = QFrame()
        header.setObjectName("HeaderBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 12, 14, 12)
        header_layout.setSpacing(10)

        title_box = QVBoxLayout()
        title = QLabel("Построение маршрута фуры (OSM + OSRM)")
        title.setObjectName("TitleLabel")
        subtitle = QLabel("Адреса → координаты (Nominatim) → маршрут (OSRM) → карта + PNG")
        subtitle.setObjectName("SubTitleLabel")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header_layout.addLayout(title_box, 1)

        self.badge = QLabel("Готово")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setStyleSheet("""
            QLabel {
              padding: 6px 10px;
              border-radius: 999px;
              background: rgba(34,197,94,0.18);
              border: 1px solid rgba(34,197,94,0.35);
              color: rgba(255,255,255,0.9);
              font-weight: 700;
              min-width: 90px;
            }
        """)
        header_layout.addWidget(self.badge)

        main_layout.addWidget(header)

        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter, 1)

        # LEFT PANEL
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(12)

        gb_order = QGroupBox("Заявка")
        form = QFormLayout(gb_order)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)

        self.le_from = QLineEdit()
        self.le_to = QLineEdit()
        self.le_from.setPlaceholderText("Напр.: Port of Poti, Georgia")
        self.le_to.setPlaceholderText("Напр.: Aktobe, Kazakhstan")
        self.le_from.setToolTip("Адрес отправления (порт/город/улица)")
        self.le_to.setToolTip("Адрес назначения (город/склад/РЦ)")

        form.addRow("Откуда:", self.le_from)
        form.addRow("Куда:", self.le_to)
        left_layout.addWidget(gb_order)

        gb_stops = QGroupBox("Промежуточные точки")
        stops_layout = QVBoxLayout(gb_stops)
        stops_layout.setContentsMargins(14, 14, 14, 14)
        stops_layout.setSpacing(10)

        self.stops_list = QListWidget()
        self.stops_list.setToolTip("Остановки (опционально). Порядок влияет на маршрут.")
        stops_layout.addWidget(self.stops_list, 1)

        stop_btns = QHBoxLayout()
        stop_btns.setSpacing(10)
        self.btn_add_stop = QPushButton("Добавить")
        self.btn_del_stop = QPushButton("Удалить")
        self.btn_up = QPushButton("Вверх")
        self.btn_down = QPushButton("Вниз")
        stop_btns.addWidget(self.btn_add_stop)
        stop_btns.addWidget(self.btn_del_stop)
        stop_btns.addWidget(self.btn_up)
        stop_btns.addWidget(self.btn_down)
        stops_layout.addLayout(stop_btns)
        left_layout.addWidget(gb_stops, 2)

        gb_params = QGroupBox("Параметры")
        pf = QFormLayout(gb_params)
        pf.setContentsMargins(14, 14, 14, 14)
        pf.setSpacing(10)

        self.sb_speed = QDoubleSpinBox()
        self.sb_speed.setRange(10, 120)
        self.sb_speed.setSuffix(" км/ч")
        self.sb_speed.setValue(70)

        self.sb_max_hours = QSpinBox()
        self.sb_max_hours.setRange(1, 200)
        self.sb_max_hours.setSuffix(" ч")
        self.sb_max_hours.setValue(72)

        self.cb_autosave = QCheckBox("Автосохранение PNG карты после построения")
        self.cb_autosave.setChecked(True)
        self.cb_autosave.setToolTip("Если включено — PNG сохранится автоматически через ~1.5 секунды после отрисовки")

        pf.addRow("Средняя скорость:", self.sb_speed)
        pf.addRow("Макс. время:", self.sb_max_hours)
        pf.addRow("", self.cb_autosave)

        left_layout.addWidget(gb_params)

        splitter.addWidget(left)

        # RIGHT PANEL
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        gb_map = QGroupBox("Карта маршрута")
        map_layout = QVBoxLayout(gb_map)
        map_layout.setContentsMargins(14, 14, 14, 14)
        map_layout.setSpacing(10)

        self.web = QWebEngineView()
        self.web.setHtml(LEAFLET_HTML_TEMPLATE)
        self.web.setMinimumHeight(380)
        map_layout.addWidget(self.web, 1)

        self.lbl_map_status = QLabel("Статус: готово")
        self.lbl_map_status.setStyleSheet("color: rgba(255,255,255,0.70);")
        map_layout.addWidget(self.lbl_map_status)

        right_layout.addWidget(gb_map, 2)

        gb_res = QGroupBox("Результат")
        res_layout = QVBoxLayout(gb_res)
        res_layout.setContentsMargins(14, 14, 14, 14)
        res_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.btn_build = QPushButton("Построить маршрут")
        self.btn_build.setObjectName("PrimaryButton")
        self.btn_build.setToolTip("Геокодинг → роутинг → отображение на карте")

        self.btn_save_png = QPushButton("Сохранить PNG карты")
        self.btn_save_png.setToolTip("Сохранить картинку карты с маршрутом в папку routes_images")

        self.btn_clear = QPushButton("Очистить")
        self.btn_clear.setObjectName("DangerButton")

        btn_row.addWidget(self.btn_build)
        btn_row.addWidget(self.btn_save_png)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch(1)

        self.lbl_summary = QLabel("Итого: —")
        self.lbl_summary.setStyleSheet("color: rgba(255,255,255,0.78); font-weight: 650;")
        btn_row.addWidget(self.lbl_summary)

        res_layout.addLayout(btn_row)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["№", "Откуда", "Куда", "км", "часы", "Комментарий"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        res_layout.addWidget(self.table, 1)

        right_layout.addWidget(gb_res, 1)

        splitter.addWidget(right)
        splitter.setSizes([430, 890])

        # wiring
        self.btn_add_stop.clicked.connect(self.add_stop)
        self.btn_del_stop.clicked.connect(self.del_stop)
        self.btn_up.clicked.connect(lambda: self.move_stop(-1))
        self.btn_down.clicked.connect(lambda: self.move_stop(1))
        self.btn_build.clicked.connect(self.build_route)
        self.btn_save_png.clicked.connect(self.save_map_png)
        self.btn_clear.clicked.connect(self.clear_all)

        # demo values
        self.le_from.setText("Port of Poti, Georgia")
        self.le_to.setText("Aktobe, Kazakhstan")
        self.stops_list.addItem(QListWidgetItem("Almaty, Kazakhstan"))

    # ----------------------------
    # Actions
    # ----------------------------
    def set_badge(self, text: str, kind: str = "ok"):
        if kind == "ok":
            css = """
            QLabel { padding: 6px 10px; border-radius: 999px;
              background: rgba(34,197,94,0.18);
              border: 1px solid rgba(34,197,94,0.35);
              color: rgba(255,255,255,0.9); font-weight: 800; min-width: 90px; }
            """
        elif kind == "warn":
            css = """
            QLabel { padding: 6px 10px; border-radius: 999px;
              background: rgba(245,158,11,0.18);
              border: 1px solid rgba(245,158,11,0.40);
              color: rgba(255,255,255,0.92); font-weight: 800; min-width: 90px; }
            """
        else:
            css = """
            QLabel { padding: 6px 10px; border-radius: 999px;
              background: rgba(239,68,68,0.18);
              border: 1px solid rgba(239,68,68,0.40);
              color: rgba(255,255,255,0.92); font-weight: 800; min-width: 90px; }
            """
        self.badge.setText(text)
        self.badge.setStyleSheet(css)

    def add_stop(self):
        text, ok = self.simple_text_input("Новая остановка", "Введите адрес/точку:")
        if ok and text.strip():
            self.stops_list.addItem(QListWidgetItem(text.strip()))

    def del_stop(self):
        row = self.stops_list.currentRow()
        if row >= 0:
            self.stops_list.takeItem(row)

    def move_stop(self, delta: int):
        row = self.stops_list.currentRow()
        if row < 0:
            return
        new_row = row + delta
        if new_row < 0 or new_row >= self.stops_list.count():
            return
        item = self.stops_list.takeItem(row)
        self.stops_list.insertItem(new_row, item)
        self.stops_list.setCurrentRow(new_row)

    def build_route(self):
        origin = self.le_from.text().strip()
        dest = self.le_to.text().strip()
        if not origin or not dest:
            QMessageBox.warning(self, "Не хватает данных", "Заполни 'Откуда' и 'Куда'.")
            return

        addresses = [origin] + [self.stops_list.item(i).text().strip() for i in range(self.stops_list.count())] + [dest]
        avg_speed = float(self.sb_speed.value())

        self.lbl_map_status.setText("Статус: геокодинг + построение маршрута…")
        self.set_badge("В работе", "warn")
        self.btn_build.setEnabled(False)
        self.btn_save_png.setEnabled(False)

        self._thread = QThread()
        self._worker = RouteWorker(addresses, avg_speed)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self.on_route_ready)
        self._worker.error.connect(self.on_route_error)

        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._thread.deleteLater)

        self._thread.start()

    def on_route_ready(self, payload: dict):
        self._last_payload = payload

        total_km = payload["stats"]["total_km"]
        total_h = payload["stats"]["total_h"]
        max_h = float(self.sb_max_hours.value())

        warn = (total_h > max_h)
        self.set_badge("ОК" if not warn else "Риск", "ok" if not warn else "warn")
        self.lbl_summary.setText(f"Итого: {total_km:.1f} км, {total_h:.1f} ч" + (f" (⚠ > {max_h:.0f} ч)" if warn else ""))

        self.render_table(payload["segments"])

        js = f"window.setRoute({json.dumps(payload)});"
        self.web.page().runJavaScript(js, self._after_js_draw)

    def _after_js_draw(self, _result):
        self.lbl_map_status.setText("Статус: маршрут построен")
        self.btn_build.setEnabled(True)
        self.btn_save_png.setEnabled(True)

        if self.cb_autosave.isChecked():
            QTimer.singleShot(1500, self.save_map_png)

    def on_route_error(self, msg: str):
        self.btn_build.setEnabled(True)
        self.btn_save_png.setEnabled(True)
        self.lbl_map_status.setText("Статус: ошибка")
        self.set_badge("Ошибка", "err")
        QMessageBox.warning(self, "Ошибка построения", msg)

    def render_table(self, segments_dicts: List[dict]):
        self.table.setRowCount(0)
        for d in segments_dicts:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(d["idx"])))
            self.table.setItem(r, 1, QTableWidgetItem(d["origin"]))
            self.table.setItem(r, 2, QTableWidgetItem(d["destination"]))
            self.table.setItem(r, 3, QTableWidgetItem(f'{float(d["km"]):.1f}'))
            self.table.setItem(r, 4, QTableWidgetItem(f'{float(d["hours"]):.2f}'))
            self.table.setItem(r, 5, QTableWidgetItem(d.get("note", "")))
        self.table.resizeColumnsToContents()

    def save_map_png(self):
        if self._last_payload is None:
            QMessageBox.information(self, "Нечего сохранять", "Сначала построй маршрут.")
            return
        try:
            path = self._save_webview_screenshot(folder_name="routes_images")
            QMessageBox.information(self, "Сохранено", f"PNG карты сохранён:\n{path}")
        except Exception as e:
            QMessageBox.warning(self, "Ошибка сохранения PNG", str(e))

    def _save_webview_screenshot(self, folder_name: str) -> str:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        out_dir = os.path.join(base_dir, folder_name)
        os.makedirs(out_dir, exist_ok=True)

        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = os.path.join(out_dir, f"map_route_{ts}.png")

        pix: QPixmap = self.web.grab()
        if pix.isNull():
            raise RuntimeError("grab() вернул пустую картинку. Увеличь задержку перед сохранением.")

        ok = pix.save(path, "PNG")
        if not ok:
            raise RuntimeError(f"Не удалось сохранить PNG: {path}")

        if not os.path.exists(path) or os.path.getsize(path) == 0:
            raise RuntimeError(f"Файл не появился или пустой: {path}")

        return path

    def clear_all(self):
        self.le_from.clear()
        self.le_to.clear()
        self.stops_list.clear()
        self.table.setRowCount(0)
        self.lbl_summary.setText("Итого: —")
        self.lbl_map_status.setText("Статус: готово")
        self._last_payload = None
        self.web.setHtml(LEAFLET_HTML_TEMPLATE)
        self.set_badge("Готово", "ok")

    @staticmethod
    def simple_text_input(title: str, label: str):
        box = QMessageBox()
        box.setWindowTitle(title)
        box.setText(label)
        le = QLineEdit()
        box.layout().addWidget(le, 1, 1)
        box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        ret = box.exec_()
        return le.text(), ret == QMessageBox.Ok


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_STYLE)
    w = MainWindow()
    w.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()