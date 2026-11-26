#!/usr/bin/env bash
# Instala el validador PDA en una instancia EC2 con Ubuntu (22.04/24.04) o Amazon Linux 2023.
#
# Uso (dentro de la instancia, desde la carpeta del proyecto):
#     bash deploy/setup_ec2.sh
#
# Qué hace:
#   1. Instala Python, venv y nginx.
#   2. Crea un entorno virtual en .venv e instala requirements.txt.
#   3. Pide la cadena de conexión de MongoDB Atlas y la guarda en /etc/pda.env (solo la lee root).
#   4. Crea el servicio "pda" (systemd): arranca solo al encender la máquina y se reinicia si falla.
#   5. Configura nginx en el puerto 80, incluido el WebSocket de "Validar en vivo".
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${SUDO_USER:-$(whoami)}"
echo "==> Proyecto: $PROJECT_DIR   (usuario del servicio: $RUN_USER)"

echo "==> 1/5 Paquetes del sistema"
if command -v apt-get >/dev/null 2>&1; then           # Ubuntu / Debian
  PKG=apt
  sudo apt-get update -y
  sudo apt-get install -y python3 python3-venv python3-pip nginx unzip
else                                                   # Amazon Linux 2023 (dnf)
  PKG=dnf
  sudo dnf install -y python3 python3-pip nginx unzip
fi

echo "==> 2/5 Entorno virtual y dependencias"
python3 -m venv "$PROJECT_DIR/.venv"
"$PROJECT_DIR/.venv/bin/pip" install --upgrade pip
"$PROJECT_DIR/.venv/bin/pip" install -r "$PROJECT_DIR/requirements.txt"

echo "==> 3/5 Conexión a MongoDB Atlas"
if [ -f /etc/pda.env ] && grep -q '^MONGO_URI=' /etc/pda.env; then
  echo "    /etc/pda.env ya existe; se conserva (bórrelo para volver a configurarlo)."
else
  echo "    Pegue la cadena de MongoDB Atlas (mongodb+srv://usuario:clave@...)."
  echo "    Deje vacío y pulse Enter para usar solo el archivo local cases.json."
  read -r -p "    MONGO_URI: " MONGO_URI
  if [ -n "$MONGO_URI" ]; then
    printf 'MONGO_URI=%s\nMONGO_DB=pda\n' "$MONGO_URI" | sudo install -m 600 /dev/stdin /etc/pda.env
  else
    printf 'MONGO_DB=pda\n' | sudo install -m 600 /dev/stdin /etc/pda.env
  fi
fi

echo "==> 4/5 Servicio systemd 'pda'"
sudo tee /etc/systemd/system/pda.service > /dev/null <<EOF
[Unit]
Description=Validador JSON/XML con automata de pila ponderado
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$PROJECT_DIR/backend
EnvironmentFile=-/etc/pda.env
ExecStart=$PROJECT_DIR/.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000 --proxy-headers
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now pda
sudo systemctl restart pda

echo "==> 5/5 nginx (puerto 80 -> 127.0.0.1:8000, con WebSocket)"
NGX_TMP="$(mktemp)"
cat > "$NGX_TMP" <<'EOF'
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    client_max_body_size 70m;            # el validador acepta payloads de hasta 64 MB

    location /ws/ {                      # WebSocket de "Validar en vivo"
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 120s;
    }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
EOF
if [ "$PKG" = apt ]; then
  sudo install -m 644 "$NGX_TMP" /etc/nginx/sites-available/pda
  sudo ln -sf /etc/nginx/sites-available/pda /etc/nginx/sites-enabled/pda
  sudo rm -f /etc/nginx/sites-enabled/default
else
  sudo install -m 644 "$NGX_TMP" /etc/nginx/conf.d/pda.conf
  # el servidor de ejemplo de nginx.conf no debe quedarse con el puerto 80
  sudo sed -i 's/ default_server//g' /etc/nginx/nginx.conf
  # si SELinux está activo, permitir que nginx se conecte al servidor Python
  command -v setsebool >/dev/null 2>&1 && sudo setsebool -P httpd_can_network_connect 1 || true
fi
rm -f "$NGX_TMP"
sudo nginx -t
sudo systemctl enable nginx
sudo systemctl restart nginx

echo "==> Comprobación"
sleep 3
curl -s http://127.0.0.1/api/health || true
echo
IP="$(curl -s --max-time 3 http://checkip.amazonaws.com || true)"
echo "Listo. Abra en el navegador:  http://${IP:-IP_PUBLICA_DE_LA_INSTANCIA}/"
echo "Ver registros del servidor:   sudo journalctl -u pda -f"
