
from flask import Flask, render_template, request, jsonify
import requests
import uuid
import time
import sqlite3
from apscheduler.schedulers.background import BackgroundScheduler
import threading
import os

app = Flask(__name__)

git init


INBOUND_ID = 1
DB_PATH = "vpn_sessions.db"
PORT = int(os.environ.get("PORT", 5051))

# --- COUNTRY LIST ---
COUNTRIES = [
    {"id": 1, "name": "USA - New York", "ip": "206.189.190.224"},
    # Keyinroq boshqa davlatlarni qo'shishingiz mumkin
]

# --- DATABASE INIT ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        uuid TEXT,
        email TEXT,
        country_id INTEGER,
        expiry_time INTEGER,
        created_at INTEGER,
        auto_rotation INTEGER DEFAULT 0
    )''')
    conn.commit()
    conn.close()

init_db()

# --- SESSION LOGIN ---
def get_session():
    session = requests.Session()
    login_url = f"{PANEL_URL}/login"
    try:
        res = session.post(login_url, data={"username": LOGIN_USER, "password": LOGIN_PASS}, timeout=5)
        if res.json().get("success"):
            return session
    except Exception as e:
        print(f"Login xatosi: {e}")
    return None

# --- VLESS GENERATOR ---
def generate_vless(country_id, duration_hours):
    country = next((c for c in COUNTRIES if c["id"] == int(country_id)), COUNTRIES[0])
    expiry_time = int((time.time() + (duration_hours * 3600)) * 1000) if duration_hours > 0 else 0
    client_uuid = str(uuid.uuid4())
    email = f"user_{int(time.time())}"
    session = get_session()
    if not session:
        return None, "Serverga bog'lanib bo'lmadi"
    add_url = f"{PANEL_URL}/xui/API/inbounds/addClient"
    client_data = {
        "id": INBOUND_ID,
        "settings": {
            "clients": [{
                "id": client_uuid,
                "email": email,
                "expiryTime": expiry_time,
                "totalGB": 0,
                "enable": True
            }]
        }
    }
    try:
        resp = session.post(add_url, json=client_data)
        if resp.status_code == 200 and resp.json().get("success"):
            vless_link = f"vless://{client_uuid}@{country['ip']}:2053?type=tcp&security=none#Sodiq_{email}"
            # DB-ga yozish
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("INSERT INTO sessions (uuid, email, country_id, expiry_time, created_at) VALUES (?, ?, ?, ?, ?)",
                      (client_uuid, email, country_id, expiry_time, int(time.time())))
            conn.commit()
            conn.close()
            return vless_link, None
        else:
            return None, "API xatolik yoki muvaffaqiyatsiz"
    except Exception as e:
        return None, f"Kalit yaratishda xatolik: {e}"

# --- SCHEDULER LOGIC ---
auto_rotation_flag = {"enabled": False, "interval": 10, "country_id": 1, "duration": 1}
scheduler = BackgroundScheduler()

def auto_rotate_job():
    if auto_rotation_flag["enabled"]:
        vless_link, err = generate_vless(auto_rotation_flag["country_id"], auto_rotation_flag["duration"])
        print(f"[AUTO-ROTATE] {time.strftime('%Y-%m-%d %H:%M:%S')} | Link: {vless_link if vless_link else err}")
        # DB-da auto_rotation flagini belgilash
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("UPDATE sessions SET auto_rotation=1 WHERE uuid=(SELECT uuid FROM sessions ORDER BY id DESC LIMIT 1)")
        conn.commit()
        conn.close()

scheduler.add_job(auto_rotate_job, 'interval', minutes=1, id='auto_rotate')
scheduler.start()

# --- ROUTES ---
@app.route('/')
def index():
    return render_template('index.html', countries=COUNTRIES)

@app.route('/generate', methods=['POST'])
def generate():
    country_id = request.form.get('country', 1)
    duration_hours = int(request.form.get('duration', 1))
    vless_link, err = generate_vless(country_id, duration_hours)
    if vless_link:
        return jsonify({"status": "success", "key": vless_link})
    else:
        return jsonify({"status": "error", "message": err})

@app.route('/rotate', methods=['POST'])
def rotate():
    country_id = request.form.get('country', 1)
    duration_hours = int(request.form.get('duration', 1))
    vless_link, err = generate_vless(country_id, duration_hours)
    if vless_link:
        return jsonify({"status": "success", "key": vless_link})
    else:
        return jsonify({"status": "error", "message": err})

@app.route('/status', methods=['GET'])
def status():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT uuid, email, expiry_time, created_at, auto_rotation FROM sessions ORDER BY id DESC LIMIT 1")
    row = c.fetchone()
    conn.close()
    if row:
        return jsonify({
            "uuid": row[0],
            "email": row[1],
            "expiry_time": row[2],
            "created_at": row[3],
            "auto_rotation": bool(row[4])
        })
    else:
        return jsonify({"status": "empty"})

@app.route('/toggle_auto', methods=['POST'])
def toggle_auto():
    enabled = request.form.get('enabled', 'false') == 'true'
    interval = int(request.form.get('interval', 10))
    country_id = int(request.form.get('country', 1))
    duration = int(request.form.get('duration', 1))
    auto_rotation_flag["enabled"] = enabled
    auto_rotation_flag["interval"] = interval
    auto_rotation_flag["country_id"] = country_id
    auto_rotation_flag["duration"] = duration
    # Update scheduler interval
    try:
        scheduler.reschedule_job('auto_rotate', trigger='interval', minutes=interval)
    except Exception:
        pass
    return jsonify({"status": "ok", "enabled": enabled, "interval": interval})

# --- ERROR HANDLER: PORT ALREADY IN USE ---
def run_app():
    try:
        app.run(host='0.0.0.0', port=PORT)
    except OSError as e:
        if "Address already in use" in str(e):
            print(f"Port {PORT} band! Boshqa port tanlang yoki uni bo'shating.")
        else:
            raise

if __name__ == '__main__':
    run_app()