# StegoChat — Covert Image Steganography Messaging App

**StegoChat** is a full-stack Flask web application for exchanging normal conversations alongside hidden messages embedded inside lossless PNG images using **vectorized NumPy LSB (Least Significant Bit) steganography** and optional **AES-256-GCM encryption**.

---

## Architecture (Free-Tier Cloud Stack)

```
[ User Browser ]
       │
       ▼ (HTTPS / WSS)
┌──────────────────────────────────────────────┐
│ Render.com (Free Web Service)                │
│ • Flask + Flask-SocketIO + Gunicorn (gthread)│
│ • Optimized NumPy Steganography Engine       │
└──────────────┬───────────────────────────────┘
               │
       ┌───────┴────────────────────────┐
       ▼                                ▼
┌──────────────────────┐     ┌──────────────────────┐
│ Neon.tech            │     │ Cloudinary           │
│ (Free PostgreSQL DB) │     │ (Free Image Storage) │
│ • Users & Passwords  │     │ • Encoded PNG Files  │
│ • Chat History       │     │ • Public HTTPS URLs  │
└──────────────────────┘     └──────────────────────┘
```

---

## Key Features & Upgrades

- **Vectorized NumPy LSB Engine (`steganography.py`)**: Fast bit-packing (`np.packbits` / `np.unpackbits`) with a 9-byte header (`STEG` magic bytes + flags + 32-bit exact length) to prevent premature truncation.
- **Optional AES-256-GCM Encryption**: Protects hidden messages with PBKDF2-HMAC-SHA256 key derivation (`100,000` iterations) and random 16-byte salt + 12-byte nonce.
- **Zero-Plaintext Storage**: Hidden secrets are **never** stored in the database; recipients decode images on demand via `/api/decode` or the standalone PNG decoder (`/api/decode-file`).
- **Cloud-Ready Storage & Database**:
  - **Neon.tech PostgreSQL** (via `DATABASE_URL`) with SQLite fallback for local development.
  - **Cloudinary** lossless PNG uploads with local UUID fallback in `static/uploads/`.
- **Security Hardening**: CSRF protection (`Flask-WTF`), `HttpOnly`/`SameSite=Lax` session cookies, 10 MB upload cap, and 16 MP decompression bomb protection.
- **Modern Real-Time UI**: Sidebar conversation switcher, user search, carrier image previews, download buttons, typing indicators, and instant WebSocket (`Flask-SocketIO`) message delivery without page reloads.

---

## Project Structure

```text
stegnochat/
├── app.py                  # Flask application, REST APIs & Cloudinary/DB integration
├── models.py               # Normalized SQLAlchemy models (User, Chat, Message)
├── steganography.py        # Vectorized NumPy LSB + AES-256-GCM engine
├── requirements.txt        # Python dependencies
├── Procfile                # Gunicorn start command for Render
├── render.yaml             # Render Blueprint configuration
├── .env.example            # Environment variable template
├── static/
│   ├── styles.css          # Custom styling paired with Bootstrap 5.3
│   ├── js/chat.js          # Async messaging, polling & decode modal logic
│   └── uploads/            # Local fallback directory for dev mode
└── templates/
    ├── index.html
    ├── login.html
    ├── register.html
    └── chat.html
```

---

## Local Development Setup

1. **Create & activate a virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate   # Windows: venv\Scripts\activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables (optional locally)**
   ```bash
   cp .env.example .env
   ```
   > If `DATABASE_URL` and `CLOUDINARY_*` are omitted, the app automatically uses local SQLite (`stegochat.db`) and `static/uploads/`.

4. **Run the server**
   ```bash
   python app.py
   ```
   Open `http://127.0.0.1:5000/` in your browser.

---

## Free Deployment Guide (Render + Neon + Cloudinary)

1. **Neon.tech (Free PostgreSQL)**
   - Create a project on [Neon.tech](https://neon.tech) and copy the `postgresql://...` connection string.
2. **Cloudinary (Free Image Hosting)**
   - Create a free account on [Cloudinary](https://cloudinary.com) and copy your **Cloud Name**, **API Key**, and **API Secret**.
3. **Render.com (Free Web Service)**
   - Push this repository to GitHub.
   - On [Render.com](https://render.com), click **New + -> Web Service** (or **Blueprint** using `render.yaml`).
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn --worker-class gthread --workers 1 --threads 50 --bind 0.0.0.0:$PORT --timeout 120 app:app`
   - Add environment variables: `SECRET_KEY`, `DATABASE_URL`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`.
