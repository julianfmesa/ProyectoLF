# Despliegue en AWS (EC2) + MongoDB Atlas

Al terminar tendrán:

- La aplicación funcionando en `http://IP_DE_SU_INSTANCIA/`.
- Los casos de prueba guardados en **MongoDB Atlas** (base de datos NoSQL en la nube, plan gratis).
- En la esquina superior derecha de la página, el indicador **● MongoDB Atlas · N casos** en verde. Si dice **● Archivo local** en naranja, la base de datos no está conectada (vean la sección "Problemas comunes").

Tiempo aproximado: 30 a 40 minutos. Hagan primero la Parte A, después la Parte B y al final vuelvan al paso A4 para autorizar la IP de la instancia.

---

## Parte A — MongoDB Atlas

1. Entren a <https://cloud.mongodb.com> y creen una cuenta.
2. **Crear el cluster:** *Create* → plan **Free** → proveedor **AWS** → región **N. Virginia (us-east-1)**, la misma que usarán en EC2 → nombre `Cluster0` → *Create Deployment*.
3. **Usuario de la base de datos:** en *Database Access* (o en la ventana que aparece al crear el cluster) creen un usuario, por ejemplo `pda_app`, con una contraseña **solo de letras y números**. Si la contraseña tiene `@ : / ? # %`, hay que escribir esos caracteres codificados en la cadena de conexión (por ejemplo `@` → `%40`).
4. **Acceso de red:** en *Network Access* → *Add IP Address*:
   - Para probar desde su computador: *Add Current IP Address*.
   - Para la instancia de AWS: la **IP elástica** de la Parte B, en la forma `X.X.X.X/32`.
   - Solo si están de afán el día de la exposición: `0.0.0.0/0` (cualquier IP). Es menos seguro; quítenlo después.
5. **Cadena de conexión:** en el cluster → *Connect* → *Drivers* → *Python*. Copien la cadena y reemplacen `<db_password>` por la contraseña. Queda así:
   ```
   mongodb+srv://pda_app:SuClave123@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0
   ```
6. **Prueba en su computador (Windows, PowerShell)**, con el entorno virtual activado:
   ```powershell
   pip install -r requirements.txt
   cd backend
   $env:MONGO_URI = "mongodb+srv://pda_app:SuClave123@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority"
   uvicorn app:app --reload
   ```
   Abran `http://127.0.0.1:8000`: el indicador debe salir en verde. En Atlas, en *Browse Collections*, deben aparecer la base de datos `pda` y la colección `cases` con los 30 casos semilla.

---

## Parte B — Servidor en AWS EC2

1. Entren a la consola de AWS y, arriba a la derecha, elijan la región **N. Virginia (us-east-1)**.
2. **EC2 → Launch instance:**
   - Nombre: `pda-validador`.
   - Imagen (AMI): **Ubuntu Server 24.04 LTS**.
   - Tipo: **t3.micro** (marcado *Free tier eligible*).
   - Key pair: *Create new key pair* → nombre `pda-key`, tipo RSA, formato `.pem`. Guarden el archivo: sin él no pueden entrar a la máquina.
   - Network settings: marquen **Allow SSH traffic from: My IP** y **Allow HTTP traffic from the internet**.
   - Storage: 8 GiB gp3.
   - *Launch instance*.
3. **IP fija:** EC2 → *Elastic IPs* → *Allocate Elastic IP address* → *Allocate*. Luego *Actions* → *Associate Elastic IP address* → elijan la instancia `pda-validador`. Así la IP no cambia cuando apaguen y prendan la máquina. **Pongan esta IP en Atlas** (paso A4).
4. **Subir el proyecto** desde PowerShell, en la carpeta donde está `pda_proyecto.zip` y `pda-key.pem`:
   ```powershell
   scp -i pda-key.pem pda_proyecto.zip ubuntu@SU_IP_ELASTICA:~
   ssh -i pda-key.pem ubuntu@SU_IP_ELASTICA
   ```
   Si Windows dice *UNPROTECTED PRIVATE KEY FILE*, corran esto una vez y repitan:
   ```powershell
   icacls pda-key.pem /inheritance:r /grant:r "$($env:USERNAME):(R)"
   ```
5. **Instalar**, ya dentro de la instancia (la terminal dice `ubuntu@ip-...`):
   ```bash
   sudo apt-get update && sudo apt-get install -y unzip
   unzip pda_proyecto.zip
   cd pda
   bash deploy/setup_ec2.sh
   ```
   El script pide la cadena `MONGO_URI` de la Parte A: péguenla y pulsen Enter. Al final muestra la respuesta de `/api/health` y la dirección para abrir en el navegador.
6. **Comprobar:** abran `http://SU_IP_ELASTICA/`. También pueden abrir `http://SU_IP_ELASTICA/api/health`, que debe responder algo como:
   ```json
   {"ok": true, "storage": "mongodb", "storage_detail": "MongoDB cluster0.xxxxx.mongodb.net / pda.cases", "cases": 30, ...}
   ```

---

## Lista de comprobación antes de exponer

- [ ] El indicador de la página dice **● MongoDB Atlas** en verde.
- [ ] *Ejecutar todos* muestra 30/30 casos correctos.
- [ ] *Guardar caso actual* → el caso nuevo aparece en Atlas (*Browse Collections* → `pda.cases`).
- [ ] *Validar en vivo (WebSocket)* muestra la barra de avance, en JSON y en XML.
- [ ] El selector JSON / XML carga los casos de cada lenguaje.

---

## Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| El indicador dice **Archivo local** (naranja) | La IP de la instancia no está en *Network Access* de Atlas, o la contraseña está mal | Revisen el paso A4. Vean el motivo con `sudo journalctl -u pda -n 30` (línea `[aviso] MongoDB no disponible ...`). Corrijan `/etc/pda.env` con `sudo nano /etc/pda.env` y luego `sudo systemctl restart pda` |
| La página no abre | El puerto 80 no está abierto | EC2 → la instancia → *Security* → *Security groups* → *Edit inbound rules* → agregar **HTTP, puerto 80, 0.0.0.0/0** |
| `502 Bad Gateway` | El servidor Python no está corriendo | `sudo systemctl status pda` y `sudo journalctl -u pda -n 50` |
| *Validar en vivo* se queda quieto | El WebSocket no pasa por nginx | El script ya lo configura; verifiquen con `sudo nginx -t` y `sudo systemctl restart nginx` |
| Cambiaron el código | Hay que reiniciar el servicio | Suban los archivos nuevos y corran `sudo systemctl restart pda` |

---

## Costos y cómo apagar todo

- Las cuentas de AWS creadas desde el 15 de julio de 2025 reciben **USD 100 en créditos** (y hasta 100 más por actividades). El plan gratis termina a los 6 meses o cuando se acaban los créditos. Una **t3.micro** está dentro de lo que cubre el plan gratis.
- La instancia y la IP pública consumen créditos mientras existan. Cuando no la usen: EC2 → la instancia → *Instance state* → **Stop**. Para volver a usarla, **Start**; la IP elástica sigue siendo la misma.
- Al terminar el curso: **Terminate** la instancia y, en *Elastic IPs*, **Release** la IP. En Atlas, el cluster gratis no cobra (Atlas pausa los clusters gratis que pasan 60 días sin conexiones).
- Recomendado: en *Billing* → *Budgets*, creen un presupuesto de USD 1 para que AWS les avise por correo.

### Si usan AWS Academy (Learner Lab) en vez de una cuenta normal

Funciona igual, pero: inicien el laboratorio (*Start Lab*) antes de entrar a la consola; usen la IP elástica (si no, la IP cambia cada vez que el laboratorio se reinicia y hay que actualizarla en Atlas); y prendan la instancia unos minutos antes de exponer, porque el laboratorio apaga las máquinas al terminar la sesión.

---

## (Opcional) HTTPS

Solo hace falta si tienen un dominio propio. Apunten el dominio a la IP elástica, abran el puerto 443 en el grupo de seguridad y en la instancia corran:
```bash
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d su-dominio.com
```
La página usa `wss://` automáticamente cuando se abre con `https://`.
