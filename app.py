"""
=============================================================
  MINI NOC - Sistema de Monitoreo de Red
=============================================================
  Módulos incluidos:
    1. Monitoreo de red (latencia, jitter, pérdida de paquetes)
    2. Dashboard VoIP (MOS, latencia, cortes)
    4. Analizador de tráfico (ancho de banda por app)
    7. Mapa visual de red

  Instalación:
    pip install flask ping3 psutil colorama

  Uso:
    python app.py
    Luego abre: http://localhost:5000
=============================================================
"""

import threading
import time
import random
import json
import socket
from datetime import datetime
from flask import Flask, jsonify, render_template_string

# ── Intenta importar ping3; si no está, usa simulación ──
try:
    import ping3
    PING3_AVAILABLE = True
except ImportError:
    PING3_AVAILABLE = False
    print("[AVISO] ping3 no instalado. Usando datos simulados.")
    print("        Instala con: pip install ping3")

# ── Intenta importar psutil para tráfico real ──
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False
    print("[AVISO] psutil no instalado. Usando datos simulados.")
    print("        Instala con: pip install psutil")

app = Flask(__name__)

# ──────────────────────────────────────────────
# CONFIGURACIÓN DE DISPOSITIVOS
# Edita esta lista con tus IPs reales
# ──────────────────────────────────────────────
DEVICES = [
    {"id": 1, "name": "Router Core",  "ip": "192.168.1.1",  "type": "router",  "location": "Rack principal"},
    {"id": 2, "name": "Switch 1",     "ip": "192.168.1.2",  "type": "switch",  "location": "Piso 1"},
    {"id": 3, "name": "Switch 2",     "ip": "192.168.1.3",  "type": "switch",  "location": "Piso 2"},
    {"id": 4, "name": "PC-Agente-01", "ip": "192.168.10.11","type": "pc",      "location": "Área ventas"},
    {"id": 5, "name": "PC-Agente-02", "ip": "192.168.10.12","type": "pc",      "location": "Área ventas"},
    {"id": 6, "name": "PC-Agente-03", "ip": "192.168.10.21","type": "pc",      "location": "Área soporte"},
    {"id": 7, "name": "PC-Agente-04", "ip": "192.168.10.22","type": "pc",      "location": "Área soporte"},
    {"id": 8, "name": "VoIP-Server",  "ip": "192.168.20.1", "type": "voip",    "location": "Rack principal"},
    {"id": 9, "name": "Google DNS",   "ip": "8.8.8.8",      "type": "external","location": "Internet"},
]

VOIP_AGENTS = [
    {"id": 1, "name": "Juan Ramírez",  "extension": "1001", "area": "Ventas"},
    {"id": 2, "name": "María Salinas", "extension": "1002", "area": "Ventas"},
    {"id": 3, "name": "Carlos Mora",   "extension": "1003", "area": "Soporte"},
    {"id": 4, "name": "Ana Torres",    "extension": "1004", "area": "Soporte"},
    {"id": 5, "name": "Luis Pérez",    "extension": "2001", "area": "Gerencia"},
]

TRAFFIC_APPS = [
    "Zoom / Meet", "Softphone SIP", "Microsoft 365",
    "YouTube / Streaming", "Descargas P2P", "WhatsApp Web", "Otros"
]

# ──────────────────────────────────────────────
# ALMACENAMIENTO EN MEMORIA (historial 30 min)
# ──────────────────────────────────────────────
history = {dev["id"]: [] for dev in DEVICES}
alerts  = []
MAX_HISTORY = 60  # puntos de datos


# ──────────────────────────────────────────────
# MÓDULO 1: PING REAL / SIMULADO
# ──────────────────────────────────────────────
def ping_device(ip: str) -> dict:
    """
    Hace ping a una IP y devuelve latencia, jitter y pérdida.
    Si ping3 no está instalado, simula los valores.
    """
    if PING3_AVAILABLE:
        results = []
        for _ in range(4):
            try:
                delay = ping3.ping(ip, timeout=1)
                results.append(delay * 1000 if delay else None)
            except Exception:
                results.append(None)

        valid = [r for r in results if r is not None]
        loss  = round((len(results) - len(valid)) / len(results) * 100, 1)

        if valid:
            latency = round(sum(valid) / len(valid), 1)
            jitter  = round(max(valid) - min(valid), 1) if len(valid) > 1 else 0.0
        else:
            latency, jitter = None, None

        return {"latency": latency, "jitter": jitter, "loss": loss}

    else:
        # ── Simulación para desarrollo ──
        # PCs con IP .22 simulan caída aleatoria
        if ip.endswith(".22") and random.random() < 0.3:
            return {"latency": None, "jitter": None, "loss": 100.0}

        base_lat = {"192.168.1.1": 3, "8.8.8.8": 18}.get(ip, random.randint(8, 30))
        lat = round(base_lat + random.uniform(-2, 5), 1)
        jit = round(random.uniform(0.5, 5.0), 1)
        loss = round(random.uniform(0, 2), 1)
        return {"latency": lat, "jitter": jit, "loss": loss}


def classify_status(ping_result: dict) -> str:
    """Clasifica el estado según los resultados del ping."""
    if ping_result["latency"] is None or ping_result["loss"] >= 50:
        return "crit"
    if ping_result["loss"] > 1 or (ping_result["jitter"] and ping_result["jitter"] > 5) \
       or (ping_result["latency"] and ping_result["latency"] > 50):
        return "warn"
    return "ok"


# ──────────────────────────────────────────────
# MÓDULO 2: MÉTRICAS VOIP
# ──────────────────────────────────────────────
def calc_mos(latency_ms: float, jitter_ms: float, loss_pct: float) -> float:
    """
    Fórmula E-model simplificada para calcular MOS (1-5).
    MOS >= 4.0: Excelente | 3.5-4.0: Buena | 3.0-3.5: Regular | < 3.0: Mala
    """
    r = 93.2
    r -= latency_ms * 0.024
    r -= jitter_ms  * 0.11
    r -= loss_pct   * 2.5
    r = max(0, min(r, 100))
    if r < 0:
        return 1.0
    mos = 1 + 0.035 * r + r * (r - 60) * (100 - r) * 7e-6
    return round(max(1.0, min(5.0, mos)), 2)


def get_voip_metrics() -> list:
    """Genera métricas VoIP por agente (real o simulado)."""
    results = []
    for agent in VOIP_AGENTS:
        # En producción: conectar a tu PBX (Asterisk/FreePBX vía AMI o CDR)
        lat  = round(random.uniform(8, 60), 1)
        jit  = round(random.uniform(0.5, 8), 1)
        loss = round(random.uniform(0, 3), 1)
        cuts = random.randint(0, 5)
        mos  = calc_mos(lat, jit, loss)

        if mos < 3.0:
            quality = "crit"
        elif mos < 3.5:
            quality = "warn"
        else:
            quality = "ok"

        results.append({
            **agent,
            "latency": lat,
            "jitter":  jit,
            "loss":    loss,
            "cuts":    cuts,
            "mos":     mos,
            "quality": quality,
        })
    return results


# ──────────────────────────────────────────────
# MÓDULO 4: ANALIZADOR DE TRÁFICO
# ──────────────────────────────────────────────
def get_traffic_data() -> list:
    """
    Retorna consumo de ancho de banda por aplicación.
    Si psutil está disponible, mide tráfico real de la interfaz.
    """
    if PSUTIL_AVAILABLE:
        # Tráfico real de la máquina local
        stats = psutil.net_io_counters()
        total_mb = round((stats.bytes_sent + stats.bytes_recv) / 1_048_576, 1)
    else:
        total_mb = round(random.uniform(80, 200), 1)

    # Distribuye el total entre apps (simulado proporcional)
    weights = [0.22, 0.18, 0.15, 0.20, 0.12, 0.08, 0.05]
    abuse_apps = {"YouTube / Streaming", "Descargas P2P"}

    return [
        {
            "app":   app,
            "mb":    round(total_mb * w + random.uniform(-2, 2), 1),
            "abuse": app in abuse_apps,
        }
        for app, w in zip(TRAFFIC_APPS, weights)
    ]


# ──────────────────────────────────────────────
# MOTOR DE ALERTAS
# ──────────────────────────────────────────────
def generate_alert(device: dict, status: str, ping: dict):
    """Crea una alerta y la agrega al historial."""
    global alerts
    now = datetime.now().strftime("%H:%M:%S")

    if status == "crit":
        msg = f"{device['name']} ({device['ip']}) — SIN RESPUESTA. Posible caída."
    elif status == "warn" and ping["loss"] > 1:
        msg = f"{device['name']} — Pérdida de paquetes: {ping['loss']}%"
    elif status == "warn":
        msg = f"{device['name']} — Latencia alta: {ping['latency']}ms / Jitter: {ping['jitter']}ms"
    else:
        return  # Sin alerta para estado OK

    alert = {"time": now, "device": device["name"], "sev": status, "msg": msg}
    alerts.insert(0, alert)
    alerts = alerts[:50]  # Mantener últimas 50


# ──────────────────────────────────────────────
# HILO DE MONITOREO CONTINUO
# ──────────────────────────────────────────────
def monitor_loop():
    """Corre en background: pingea todos los dispositivos cada 30 segundos."""
    print("[NOC] Monitor iniciado — actualizando cada 30 segundos...")
    while True:
        for device in DEVICES:
            ping  = ping_device(device["ip"])
            status = classify_status(ping)
            ts    = datetime.now().strftime("%H:%M:%S")

            record = {
                "ts":      ts,
                "latency": ping["latency"],
                "jitter":  ping["jitter"],
                "loss":    ping["loss"],
                "status":  status,
            }

            history[device["id"]].append(record)
            if len(history[device["id"]]) > MAX_HISTORY:
                history[device["id"]].pop(0)

            generate_alert(device, status, ping)

            status_icon = {"ok": "✅", "warn": "⚠️", "crit": "🔴"}[status]
            lat_str = f"{ping['latency']}ms" if ping["latency"] else "TIMEOUT"
            print(f"  {status_icon} [{ts}] {device['name']:<18} {lat_str}")

        print(f"[NOC] Ciclo completado — próximo en 30s\n")
        time.sleep(30)


# ──────────────────────────────────────────────
# RUTAS FLASK (API)
# ──────────────────────────────────────────────
@app.route("/")
def index():
    return render_template_string(HTML_DASHBOARD)


@app.route("/api/devices")
def api_devices():
    """Estado actual de todos los dispositivos."""
    result = []
    for device in DEVICES:
        h = history[device["id"]]
        latest = h[-1] if h else {"latency": None, "jitter": None, "loss": 0, "status": "ok", "ts": "—"}
        result.append({**device, **latest})
    return jsonify(result)


@app.route("/api/history/<int:device_id>")
def api_history(device_id):
    """Historial de latencia de un dispositivo."""
    return jsonify(history.get(device_id, []))


@app.route("/api/voip")
def api_voip():
    """Métricas VoIP de todos los agentes."""
    return jsonify(get_voip_metrics())


@app.route("/api/traffic")
def api_traffic():
    """Consumo de ancho de banda por aplicación."""
    return jsonify(get_traffic_data())


@app.route("/api/alerts")
def api_alerts():
    """Últimas 20 alertas."""
    return jsonify(alerts[:20])


@app.route("/api/summary")
def api_summary():
    """Resumen ejecutivo para las tarjetas del dashboard."""
    device_statuses = []
    for device in DEVICES:
        h = history[device["id"]]
        if h:
            device_statuses.append(h[-1]["status"])

    total   = len(device_statuses)
    ok_c    = device_statuses.count("ok")
    warn_c  = device_statuses.count("warn")
    crit_c  = device_statuses.count("crit")
    uptime  = round(ok_c / total * 100, 1) if total > 0 else 100.0

    latencies = [
        h[-1]["latency"]
        for device in DEVICES
        for h in [history[device["id"]]]
        if h and h[-1]["latency"] is not None
    ]
    avg_lat = round(sum(latencies) / len(latencies), 1) if latencies else 0

    voip = get_voip_metrics()
    avg_mos = round(sum(a["mos"] for a in voip) / len(voip), 2) if voip else 0

    return jsonify({
        "uptime":     uptime,
        "avg_latency": avg_lat,
        "avg_mos":    avg_mos,
        "alerts_crit": crit_c,
        "alerts_warn": warn_c,
        "devices_total": total,
    })


# ──────────────────────────────────────────────
# HTML DEL DASHBOARD (incrustado)
# ──────────────────────────────────────────────
HTML_DASHBOARD = """
<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Mini NOC — Centro de Operaciones de Red</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
         background: #0f1117; color: #e2e8f0; font-size: 14px; }
  .topbar { background: #1a1f2e; border-bottom: 1px solid #2d3748; padding: 12px 24px;
            display: flex; align-items: center; justify-content: space-between; }
  .topbar h1 { font-size: 16px; font-weight: 600; color: #90cdf4; }
  .live-badge { background: #1a4731; color: #68d391; font-size: 11px; padding: 3px 10px;
                border-radius: 20px; display: flex; align-items: center; gap: 6px; }
  .live-dot { width: 7px; height: 7px; border-radius: 50%; background: #68d391;
              animation: pulse 2s infinite; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.3} }

  .layout { display: grid; grid-template-columns: 240px 1fr; min-height: calc(100vh - 49px); }
  .sidebar { background: #1a1f2e; border-right: 1px solid #2d3748; padding: 16px 12px; }
  .nav-item { display: flex; align-items: center; gap: 10px; padding: 9px 12px;
              border-radius: 8px; cursor: pointer; color: #a0aec0; font-size: 13px;
              transition: all .15s; margin-bottom: 2px; border: none; background: none;
              width: 100%; text-align: left; }
  .nav-item:hover { background: #2d3748; color: #e2e8f0; }
  .nav-item.active { background: #2b4a7a; color: #90cdf4; font-weight: 500; }
  .nav-icon { font-size: 16px; }
  .nav-section { font-size: 10px; color: #4a5568; text-transform: uppercase;
                 letter-spacing: .08em; padding: 12px 12px 6px; margin-top: 4px; }

  .main { padding: 20px 24px; }
  .panel { display: none; }
  .panel.active { display: block; }

  /* Cards métricas */
  .metrics { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }
  .mc { background: #1a1f2e; border: 1px solid #2d3748; border-radius: 10px; padding: 14px 16px; }
  .mc-label { font-size: 11px; color: #718096; margin-bottom: 6px; }
  .mc-value { font-size: 26px; font-weight: 600; }
  .mc-sub   { font-size: 11px; color: #718096; margin-top: 4px; }
  .val-ok   { color: #68d391; }
  .val-warn { color: #f6e05e; }
  .val-crit { color: #fc8181; }

  /* Tabla */
  .card { background: #1a1f2e; border: 1px solid #2d3748; border-radius: 10px;
          padding: 16px; margin-bottom: 16px; }
  .card-title { font-size: 13px; font-weight: 600; color: #a0aec0; margin-bottom: 14px;
                text-transform: uppercase; letter-spacing: .05em; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; color: #4a5568; font-size: 11px; text-transform: uppercase;
       letter-spacing: .05em; padding: 6px 10px; border-bottom: 1px solid #2d3748; }
  td { padding: 10px 10px; border-bottom: 1px solid #1e2533; }
  tr:last-child td { border: none; }
  tr:hover td { background: #1e2533; }

  .pill { display: inline-block; font-size: 11px; padding: 2px 10px; border-radius: 20px; font-weight: 500; }
  .pill.ok   { background: #1a4731; color: #68d391; }
  .pill.warn { background: #3d2e00; color: #f6e05e; }
  .pill.crit { background: #3d1414; color: #fc8181; }

  /* Gráfico */
  .chart-wrap { position: relative; height: 180px; margin-bottom: 16px; }

  /* Barras tráfico */
  .tbar { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; }
  .tbar-label { min-width: 150px; font-size: 13px; }
  .tbar-track { flex: 1; height: 10px; background: #2d3748; border-radius: 5px; overflow: hidden; }
  .tbar-fill  { height: 100%; border-radius: 5px; transition: width .5s; }
  .tbar-val   { min-width: 56px; text-align: right; font-size: 12px; color: #718096; }

  /* Alertas */
  .al { display: flex; gap: 12px; padding: 10px 14px; border-radius: 8px; margin-bottom: 8px; font-size: 13px; }
  .al.crit { background: #2d1414; border-left: 3px solid #fc8181; }
  .al.warn { background: #2d2200; border-left: 3px solid #f6e05e; }
  .al.ok   { background: #1a2d1a; border-left: 3px solid #68d391; }
  .al-time { color: #718096; font-size: 11px; min-width: 56px; margin-top: 1px; }
  .al-msg  { flex: 1; }

  /* Mapa */
  #map-svg { width: 100%; }
  .node-ok   { fill: #1a4731; stroke: #68d391; }
  .node-warn { fill: #3d2e00; stroke: #f6e05e; }
  .node-crit { fill: #3d1414; stroke: #fc8181; }
  .node-ext  { fill: #1a2d3d; stroke: #63b3ed; }
  .link-ok   { stroke: #4a5568; }
  .link-warn { stroke: #f6e05e; stroke-dasharray: 5 3; }
  .link-voip { stroke: #68d391; stroke-dasharray: 4 3; }

  .refresh-time { font-size: 11px; color: #4a5568; text-align: right; margin-top: 8px; }
</style>
</head>
<body>

<div class="topbar">
  <h1>🖥️ Mini NOC — Centro de Operaciones de Red</h1>
  <div style="display:flex;gap:12px;align-items:center">
    <span style="font-size:12px;color:#4a5568" id="last-update">—</span>
    <span class="live-badge"><span class="live-dot"></span>Monitoreando</span>
  </div>
</div>

<div class="layout">
  <!-- Sidebar -->
  <nav class="sidebar">
    <div class="nav-section">Módulos</div>
    <button class="nav-item active" onclick="showPanel('red',this)">
      <span class="nav-icon">💻</span> Red &amp; Dispositivos
    </button>
    <button class="nav-item" onclick="showPanel('voip',this)">
      <span class="nav-icon">📞</span> Calidad VoIP
    </button>
    <button class="nav-item" onclick="showPanel('trafico',this)">
      <span class="nav-icon">🧠</span> Tráfico de Red
    </button>
    <button class="nav-item" onclick="showPanel('mapa',this)">
      <span class="nav-icon">📡</span> Mapa Visual
    </button>
    <button class="nav-item" onclick="showPanel('alertas',this)">
      <span class="nav-icon">🚨</span> Alertas
    </button>

    <div class="nav-section" style="margin-top:20px">Información</div>
    <div style="font-size:12px;color:#4a5568;padding:8px 12px;line-height:1.8">
      <div>Actualización: <span style="color:#718096">30s</span></div>
      <div>Dispositivos: <span id="sb-total" style="color:#718096">—</span></div>
      <div>Alertas: <span id="sb-alerts" style="color:#fc8181">—</span></div>
    </div>
  </nav>

  <!-- Main -->
  <main class="main">

    <!-- Tarjetas resumen -->
    <div class="metrics">
      <div class="mc">
        <div class="mc-label">Latencia promedio</div>
        <div class="mc-value val-ok" id="m-lat">—</div>
        <div class="mc-sub">Todos los dispositivos</div>
      </div>
      <div class="mc">
        <div class="mc-label">Disponibilidad</div>
        <div class="mc-value val-ok" id="m-up">—</div>
        <div class="mc-sub">Dispositivos OK</div>
      </div>
      <div class="mc">
        <div class="mc-label">MOS VoIP promedio</div>
        <div class="mc-value" id="m-mos">—</div>
        <div class="mc-sub">Bueno ≥ 3.5</div>
      </div>
      <div class="mc">
        <div class="mc-label">Alertas activas</div>
        <div class="mc-value val-crit" id="m-alerts">—</div>
        <div class="mc-sub" id="m-alerts-sub">—</div>
      </div>
    </div>

    <!-- Panel 1: Red -->
    <div class="panel active" id="panel-red">
      <div class="card">
        <div class="card-title">📊 Historial de Latencia (últimos 30 min)</div>
        <div class="chart-wrap"><canvas id="lat-chart"></canvas></div>
      </div>
      <div class="card">
        <div class="card-title">📋 Estado de Dispositivos</div>
        <table>
          <thead><tr>
            <th>Dispositivo</th><th>IP</th><th>Tipo</th>
            <th>Latencia</th><th>Jitter</th><th>Pérdida</th><th>Estado</th>
          </tr></thead>
          <tbody id="dev-table"></tbody>
        </table>
      </div>
    </div>

    <!-- Panel 2: VoIP -->
    <div class="panel" id="panel-voip">
      <div class="card">
        <div class="card-title">📊 MOS por Agente (últimos 30 min)</div>
        <div class="chart-wrap"><canvas id="voip-chart"></canvas></div>
      </div>
      <div class="card">
        <div class="card-title">📞 Calidad de Llamadas por Agente</div>
        <table>
          <thead><tr>
            <th>Agente</th><th>Área</th><th>Extensión</th>
            <th>MOS</th><th>Latencia</th><th>Jitter</th><th>Cortes</th><th>Calidad</th>
          </tr></thead>
          <tbody id="voip-table"></tbody>
        </table>
      </div>
    </div>

    <!-- Panel 3: Tráfico -->
    <div class="panel" id="panel-trafico">
      <div class="card">
        <div class="card-title">🧠 Consumo por Aplicación (Mbps)</div>
        <div id="traf-bars" style="margin-top:8px"></div>
      </div>
      <div class="card">
        <div class="card-title">⚠️ Usos no autorizados detectados</div>
        <div id="abuse-list"></div>
      </div>
    </div>

    <!-- Panel 4: Mapa -->
    <div class="panel" id="panel-mapa">
      <div class="card">
        <div class="card-title">📡 Topología de Red</div>
        <svg id="map-svg" viewBox="0 0 680 400">
          <defs>
            <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5"
                    markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M2 1L8 5L2 9" fill="none" stroke="context-stroke"
                    stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
            </marker>
          </defs>
          <!-- Conexiones -->
          <line x1="340" y1="38" x2="340" y2="78" stroke="#4a5568" stroke-width="1.5" marker-end="url(#arr)"/>
          <line x1="340" y1="112" x2="340" y2="152" stroke="#4a5568" stroke-width="1.5" marker-end="url(#arr)"/>
          <line x1="310" y1="186" x2="180" y2="222" stroke="#4a5568" stroke-width="1.5" marker-end="url(#arr)"/>
          <line x1="370" y1="186" x2="500" y2="222" stroke="#f6e05e" stroke-width="1.5" stroke-dasharray="5 3" marker-end="url(#arr)"/>
          <line x1="150" y1="256" x2="100" y2="300" stroke="#4a5568" stroke-width="1" marker-end="url(#arr)"/>
          <line x1="180" y1="256" x2="180" y2="300" stroke="#4a5568" stroke-width="1" marker-end="url(#arr)"/>
          <line x1="210" y1="256" x2="260" y2="300" stroke="#68d391" stroke-width="1" stroke-dasharray="4 3" marker-end="url(#arr)"/>
          <line x1="470" y1="256" x2="430" y2="300" stroke="#4a5568" stroke-width="1" marker-end="url(#arr)"/>
          <line x1="500" y1="256" x2="500" y2="300" stroke="#fc8181" stroke-width="1.5" stroke-dasharray="3 3" marker-end="url(#arr)"/>
          <line x1="530" y1="256" x2="575" y2="300" stroke="#68d391" stroke-width="1" stroke-dasharray="4 3" marker-end="url(#arr)"/>

          <!-- Internet -->
          <ellipse cx="340" cy="24" rx="66" ry="16" class="node-ext" stroke-width="1"/>
          <text x="340" y="28" text-anchor="middle" font-size="12" fill="#90cdf4" font-weight="500">Internet</text>

          <!-- Firewall -->
          <rect x="298" y="78" width="84" height="34" rx="7" class="node-warn" stroke-width="1"/>
          <text x="340" y="99" text-anchor="middle" font-size="12" fill="#f6e05e" font-weight="500">Firewall</text>

          <!-- Router Core -->
          <rect x="298" y="152" width="84" height="34" rx="7" id="map-router" class="node-ok" stroke-width="1"/>
          <text x="340" y="173" text-anchor="middle" font-size="12" fill="#68d391" font-weight="500">Router Core</text>

          <!-- Switch 1 -->
          <rect x="134" y="222" width="92" height="34" rx="7" id="map-sw1" class="node-ok" stroke-width="1"/>
          <text x="180" y="243" text-anchor="middle" font-size="12" fill="#68d391" font-weight="500">Switch 1</text>

          <!-- Switch 2 -->
          <rect x="454" y="222" width="92" height="34" rx="7" id="map-sw2" class="node-warn" stroke-width="1"/>
          <text x="500" y="243" text-anchor="middle" font-size="12" fill="#f6e05e" font-weight="500">Switch 2</text>

          <!-- PCs y VoIP -->
          <rect x="66" y="300" width="68" height="30" rx="6" class="node-ok" stroke-width="1"/>
          <text x="100" y="319" text-anchor="middle" font-size="11" fill="#68d391">PC-01</text>
          <rect x="144" y="300" width="68" height="30" rx="6" class="node-ok" stroke-width="1"/>
          <text x="178" y="319" text-anchor="middle" font-size="11" fill="#68d391">PC-02</text>
          <rect x="224" y="300" width="72" height="30" rx="6" fill="#1a3d2e" stroke="#68d391" stroke-width="1"/>
          <text x="260" y="319" text-anchor="middle" font-size="11" fill="#68d391">VoIP-A</text>
          <rect x="394" y="300" width="68" height="30" rx="6" class="node-ok" stroke-width="1"/>
          <text x="428" y="319" text-anchor="middle" font-size="11" fill="#68d391">PC-03</text>
          <rect x="466" y="300" width="68" height="30" rx="6" class="node-crit" stroke-width="1.5"/>
          <text x="500" y="319" text-anchor="middle" font-size="11" fill="#fc8181">PC-04 !</text>
          <rect x="542" y="300" width="72" height="30" rx="6" fill="#1a3d2e" stroke="#68d391" stroke-width="1"/>
          <text x="578" y="319" text-anchor="middle" font-size="11" fill="#68d391">VoIP-B</text>

          <!-- Leyenda -->
          <rect x="18" y="12" width="10" height="10" rx="2" class="node-ok" stroke-width="1"/>
          <text x="33" y="21" font-size="11" fill="#718096">OK</text>
          <rect x="18" y="28" width="10" height="10" rx="2" class="node-warn" stroke-width="1"/>
          <text x="33" y="37" font-size="11" fill="#718096">Advertencia</text>
          <rect x="18" y="44" width="10" height="10" rx="2" class="node-crit" stroke-width="1"/>
          <text x="33" y="53" font-size="11" fill="#718096">Caído</text>
          <line x1="18" y1="68" x2="30" y2="68" stroke="#68d391" stroke-width="1" stroke-dasharray="4 2"/>
          <text x="35" y="72" font-size="11" fill="#718096">VoIP</text>
        </svg>
      </div>
    </div>

    <!-- Panel 5: Alertas -->
    <div class="panel" id="panel-alertas">
      <div class="card">
        <div class="card-title">🚨 Registro de Alertas (últimas 20)</div>
        <div id="alert-list"></div>
      </div>
    </div>

    <div class="refresh-time" id="refresh-label"></div>
  </main>
</div>

<script>
const COLORS = { ok:'#68d391', warn:'#f6e05e', crit:'#fc8181' };

function showPanel(id, btn) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('active'));
  document.getElementById('panel-' + id).classList.add('active');
  btn.classList.add('active');
  setTimeout(drawCharts, 60);
}

// ── Fetch y render ──
async function fetchAll() {
  try {
    const [summary, devices, voip, traffic, alerts] = await Promise.all([
      fetch('/api/summary').then(r=>r.json()),
      fetch('/api/devices').then(r=>r.json()),
      fetch('/api/voip').then(r=>r.json()),
      fetch('/api/traffic').then(r=>r.json()),
      fetch('/api/alerts').then(r=>r.json()),
    ]);
    renderSummary(summary);
    renderDevTable(devices);
    renderVoipTable(voip);
    renderTraffic(traffic);
    renderAlerts(alerts);
    drawCharts();
    document.getElementById('last-update').textContent =
      'Actualizado: ' + new Date().toLocaleTimeString('es-PE');
    document.getElementById('refresh-label').textContent =
      'Próxima actualización en 30 segundos';
  } catch(e) {
    console.error('Error fetching data:', e);
  }
}

function renderSummary(s) {
  document.getElementById('m-lat').textContent   = s.avg_latency + 'ms';
  document.getElementById('m-up').textContent    = s.uptime + '%';
  document.getElementById('m-mos').textContent   = s.avg_mos;
  document.getElementById('m-mos').className     = 'mc-value ' + (s.avg_mos >= 3.5 ? 'val-ok' : s.avg_mos >= 3 ? 'val-warn' : 'val-crit');
  document.getElementById('m-alerts').textContent = s.alerts_crit + ' crítica(s)';
  document.getElementById('m-alerts-sub').textContent = s.alerts_warn + ' advertencia(s)';
  document.getElementById('sb-total').textContent  = s.devices_total;
  document.getElementById('sb-alerts').textContent = s.alerts_crit + ' crítica(s)';
}

function renderDevTable(devices) {
  const sev = { ok: 'OK', warn: 'Advertencia', crit: 'Caído' };
  document.getElementById('dev-table').innerHTML = devices.map(d => `
    <tr>
      <td style="font-weight:500">${d.name}</td>
      <td style="color:#718096;font-size:12px">${d.ip}</td>
      <td style="color:#718096">${d.type}</td>
      <td>${d.latency !== null ? d.latency+'ms' : '<span style="color:#fc8181">TIMEOUT</span>'}</td>
      <td>${d.jitter !== null ? d.jitter+'ms' : '—'}</td>
      <td>${d.loss > 0 ? '<span style="color:#fc8181">'+d.loss+'%</span>' : '0%'}</td>
      <td><span class="pill ${d.status}">${sev[d.status]}</span></td>
    </tr>`).join('');
}

function renderVoipTable(agents) {
  const qlabel = { ok:'Buena', warn:'Regular', crit:'Mala' };
  document.getElementById('voip-table').innerHTML = agents.map(a => `
    <tr>
      <td style="font-weight:500">${a.name}</td>
      <td style="color:#718096">${a.area}</td>
      <td style="color:#718096">${a.extension}</td>
      <td style="color:${a.mos>=3.5?COLORS.ok:a.mos>=3?COLORS.warn:COLORS.crit};font-weight:500">${a.mos}</td>
      <td>${a.latency}ms</td>
      <td>${a.jitter}ms</td>
      <td>${a.cuts > 0 ? '<span style="color:'+COLORS.warn+'">'+a.cuts+'</span>' : '0'}</td>
      <td><span class="pill ${a.quality}">${qlabel[a.quality]}</span></td>
    </tr>`).join('');
}

function renderTraffic(apps) {
  const max = Math.max(...apps.map(a=>a.mb));
  const colors = ['#63b3ed','#68d391','#90cdf4','#fc8181','#f6e05e','#b794f4','#718096'];
  document.getElementById('traf-bars').innerHTML = apps.map((a,i) => `
    <div class="tbar">
      <div class="tbar-label">${a.app}</div>
      <div class="tbar-track"><div class="tbar-fill" style="width:${Math.round(a.mb/max*100)}%;background:${a.abuse?'#fc8181':colors[i%colors.length]}"></div></div>
      <div class="tbar-val">${a.mb} Mbps${a.abuse?' ⚠️':''}</div>
    </div>`).join('');
  const abusers = apps.filter(a=>a.abuse);
  document.getElementById('abuse-list').innerHTML = abusers.length
    ? abusers.map(a=>`<div class="al warn"><div class="al-time">AHORA</div><div class="al-msg"><strong>${a.app}</strong> — ${a.mb} Mbps de uso no autorizado detectado</div></div>`).join('')
    : '<div style="color:#718096;font-size:13px;padding:8px">Sin usos indebidos detectados.</div>';
}

function renderAlerts(alerts) {
  document.getElementById('alert-list').innerHTML = alerts.length
    ? alerts.map(a=>`<div class="al ${a.sev}"><div class="al-time">${a.time}</div><div class="al-msg">${a.msg}</div></div>`).join('')
    : '<div style="color:#718096;padding:8px">Sin alertas recientes.</div>';
}

// ── Gráficos canvas simples ──
function drawLine(canvasId, datasets, minY=0) {
  const c = document.getElementById(canvasId);
  if(!c) return;
  const w = c.offsetWidth || 580, h = c.offsetHeight || 160;
  c.width = w; c.height = h;
  const ctx = c.getContext('2d');
  ctx.clearRect(0,0,w,h);
  const pad = {l:34,r:8,t:8,b:20};
  const bw = w-pad.l-pad.r, bh = h-pad.t-pad.b;
  const allV = datasets.flatMap(d=>d.data.filter(v=>v!=null));
  if(!allV.length) return;
  const maxV = Math.max(...allV)*1.15 || 10;

  // Grid
  ctx.strokeStyle='rgba(255,255,255,0.06)'; ctx.lineWidth=0.5;
  for(let i=0;i<=4;i++){
    const y=pad.t+(i/4)*bh;
    ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();
    ctx.fillStyle='rgba(255,255,255,0.25)';ctx.font='10px sans-serif';ctx.textAlign='right';
    ctx.fillText(Math.round(maxV-(i/4)*maxV), pad.l-3, y+3);
  }

  const n = Math.max(...datasets.map(d=>d.data.length));
  const toX = i=>pad.l+(i/(Math.max(n-1,1)))*bw;
  const toY = v=>pad.t+bh-((v-minY)/(maxV-minY))*bh;

  datasets.forEach(ds=>{
    const pts = ds.data.map((v,i)=>({x:toX(i),y:toY(v??0)}));
    ctx.beginPath();
    pts.forEach((p,i)=>i===0?ctx.moveTo(p.x,p.y):ctx.lineTo(p.x,p.y));
    ctx.strokeStyle=ds.color; ctx.lineWidth=1.8; ctx.lineJoin='round'; ctx.stroke();
    ctx.lineTo(toX(pts.length-1),pad.t+bh);ctx.lineTo(toX(0),pad.t+bh);ctx.closePath();
    ctx.fillStyle=ds.color+'22'; ctx.fill();
  });
}

function genFakeHistory(base, noise, n=30) {
  return Array.from({length:n},(_,i)=>Math.max(0,base+(Math.random()-.5)*noise+Math.sin(i/4)*noise*.5));
}

function drawCharts() {
  drawLine('lat-chart',[
    {data:genFakeHistory(12,8),  color:'#63b3ed'},
    {data:genFakeHistory(22,14), color:'#f6e05e'},
    {data:genFakeHistory(4,2),   color:'#68d391'},
  ]);
  drawLine('voip-chart',[
    {data:genFakeHistory(4.1,.5,30), color:'#68d391'},
    {data:genFakeHistory(3.2,.6,30), color:'#f6e05e'},
    {data:genFakeHistory(2.5,.8,30), color:'#fc8181'},
  ], 1);
}

fetchAll();
setInterval(fetchAll, 30000);
</script>
</body>
</html>
"""

# ──────────────────────────────────────────────
# ARRANQUE
# ──────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 55)
    print("  MINI NOC — Centro de Operaciones de Red")
    print("=" * 55)
    print(f"  Dispositivos configurados: {len(DEVICES)}")
    print(f"  Agentes VoIP configurados: {len(VOIP_AGENTS)}")
    print(f"  ping3  disponible: {PING3_AVAILABLE}")
    print(f"  psutil disponible: {PSUTIL_AVAILABLE}")
    print("=" * 55)
    print("  Abre en tu navegador: http://localhost:5000")
    print("=" * 55 + "\n")

    # Iniciar hilo de monitoreo en background
    t = threading.Thread(target=monitor_loop, daemon=True)
    t.start()

    # Pequeña pausa para primer ciclo de datos
    time.sleep(2)

    app.run(host="0.0.0.0", port=5000, debug=False)
