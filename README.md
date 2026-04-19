# 🖥️ Mini NOC — Centro de Operaciones de Red

Sistema de monitoreo de red todo-en-uno con Python + Flask.

## Módulos incluidos
| # | Módulo | Descripción |
|---|--------|-------------|
| 1 | **Red & Dispositivos** | Latencia, jitter, pérdida de paquetes en tiempo real |
| 2 | **Calidad VoIP** | MOS, latencia, cortes por agente/área |
| 4 | **Tráfico de Red** | Ancho de banda por app, usos no autorizados |
| 7 | **Mapa Visual** | Topología con colores por estado |

---

## ⚙️ Instalación en VS Code

### 1. Abre la terminal en VS Code
`Ctrl + `` ` `` ` (tecla de acento grave)

### 2. Instala las dependencias
```bash
pip install -r requirements.txt
```

### 3. (Opcional) En Windows, ping3 necesita permisos de administrador
Ejecuta VS Code como Administrador, o usa el modo simulación.

### 4. Ejecuta el servidor
```bash
python app.py
```

### 5. Abre el dashboard
Navega a: **http://localhost:5000**

---

## 🔧 Configura tus dispositivos reales

Edita la sección `DEVICES` en `app.py`:

```python
DEVICES = [
    {"id": 1, "name": "Mi Router",  "ip": "192.168.0.1",  "type": "router",  "location": "Rack"},
    {"id": 2, "name": "PC-Agente1", "ip": "192.168.0.10", "type": "pc",      "location": "Piso 1"},
    # Agrega todos tus equipos aquí...
]
```

## 📞 Conecta a tu PBX (VoIP real)

En la función `get_voip_metrics()` en `app.py`, conecta a Asterisk vía AMI:
```python
# Instala: pip install panoramisk
import panoramisk
# Consulta CDR/RTT de tu PBX
```

## 🗄️ Agrega PostgreSQL (persistencia)

```bash
pip install psycopg2-binary
```
Luego en `app.py` reemplaza el dict `history` por inserciones a PostgreSQL.

---

## 📋 Requisitos
- Python 3.9+
- Flask, ping3, psutil
- VS Code con extensión Python

## ❓ Errores comunes

| Error | Solución |
|-------|----------|
| `ping3` timeout en todos | Ejecuta como administrador |
| `Port 5000 in use` | Cambia `port=5000` por `port=5001` |
| Dispositivos siempre OK | Verifica que las IPs sean alcanzables |
