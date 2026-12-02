"""StegoChat Flask application configured for Render, Neon PostgreSQL, and Cloudinary."""

from functools import wraps
from io import BytesIO
import os
import re
import uuid

import cloudinary
import cloudinary.uploader
from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_wtf.csrf import CSRFProtect
from PIL import Image
import requests
from sqlalchemy.exc import IntegrityError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from models import Chat, Message, User, db
from steganography import (
    InvalidPassphraseError,
    PassphraseRequiredError,
    SteganographyError,
    decode_image,
    encode_image,
    inspect_image,
)

load_dotenv()

# ---------------- App Configuration ----------------
app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB upload cap
app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "static", "uploads")
app.config["ALLOWED_EXTENSIONS"] = {"png", "jpg", "jpeg", "webp", "bmp"}

# Security cookie settings
is_production = bool(os.environ.get("RENDER") or os.environ.get("FLASK_ENV") == "production")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = is_production

# Database configuration: Neon PostgreSQL in production, SQLite locally
database_url = os.environ.get("DATABASE_URL", "sqlite:///stegochat.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
}

# Cloudinary configuration (optional; falls back to local disk if env vars are absent)
CLOUDINARY_CLOUD_NAME = os.environ.get("CLOUDINARY_CLOUD_NAME", "").strip()
CLOUDINARY_API_KEY = os.environ.get("CLOUDINARY_API_KEY", "").strip()
CLOUDINARY_API_SECRET = os.environ.get("CLOUDINARY_API_SECRET", "").strip()
CLOUDINARY_ENABLED = bool(CLOUDINARY_CLOUD_NAME and CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET)

if CLOUDINARY_ENABLED:
    cloudinary.config(
        cloud_name=CLOUDINARY_CLOUD_NAME,
        api_key=CLOUDINARY_API_KEY,
        api_secret=CLOUDINARY_API_SECRET,
        secure=True,
    )

csrf = CSRFProtect(app)
db.init_app(app)
socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
with app.app_context():
    db.create_all()


# ---------------- Helpers ----------------
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]


def login_required(api: bool = False):
    """Protect view and API endpoints."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                if api:
                    return jsonify({"error": "Authentication required."}), 401
                return redirect(url_for("login"))
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_or_create_chat(user_a_id: int, user_b_id: int) -> Chat:
    """Fetch or create a canonical 1-on-1 chat where user1_id < user2_id."""
    u1, u2 = sorted((user_a_id, user_b_id))
    chat = Chat.query.filter_by(user1_id=u1, user2_id=u2).first()
    if chat:
        return chat

    chat = Chat(user1_id=u1, user2_id=u2)
    db.session.add(chat)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        chat = Chat.query.filter_by(user1_id=u1, user2_id=u2).first()
    return chat


def convert_stream_to_png(file_stream) -> BytesIO:
    """Validate an uploaded image and convert it losslessly to RGB PNG in memory."""
    file_stream.seek(0)
    try:
        with Image.open(file_stream) as img:
            rgb_img = img.convert("RGB")
            output = BytesIO()
            rgb_img.save(output, format="PNG", optimize=False)
            output.seek(0)
            return output
    except Image.DecompressionBombError as exc:
        raise SteganographyError("Image exceeds maximum allowed resolution (16 MP).") from exc
    except Exception as exc:
        raise SteganographyError("Invalid or corrupted image file.") from exc


def store_png_image(png_buffer: BytesIO) -> str:
    """Upload PNG bytes to Cloudinary (or local UUID storage in dev) and return URL."""
    png_buffer.seek(0)
    unique_id = uuid.uuid4().hex

    if CLOUDINARY_ENABLED:
        result = cloudinary.uploader.upload(
            png_buffer,
            folder="stegnochat",
            public_id=unique_id,
            resource_type="image",
            format="png",
        )
        return result["secure_url"]

    filename = f"{unique_id}.png"
    local_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    with open(local_path, "wb") as f:
        f.write(png_buffer.read())
    return url_for("static", filename=f"uploads/{filename}")


def fetch_image_bytes(image_url: str) -> BytesIO:
    """Load image bytes from Cloudinary HTTPS URL or local static uploads directory."""
    if image_url.startswith(("http://", "https://")):
        resp = requests.get(image_url, timeout=15)
        resp.raise_for_status()
        return BytesIO(resp.content)

    filename = os.path.basename(image_url)
    local_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    if not os.path.isfile(local_path):
        raise FileNotFoundError("Image file no longer exists on local storage.")

    with open(local_path, "rb") as f:
        return BytesIO(f.read())


def serialize_message(msg: Message, current_user_id: int | None = None) -> dict:
    return {
        "id": msg.id,
        "chat_id": msg.chat_id,
        "sender_id": msg.sender_id,
        "sender": msg.sender.username,
        "is_mine": (msg.sender_id == current_user_id) if current_user_id is not None else False,
        "body": msg.body,
        "image_url": msg.image_url,
        "has_hidden_data": msg.has_hidden_data,
        "is_encrypted": msg.is_encrypted,
        "created_at": msg.created_at.isoformat(),
    }


# ---------------- Error Handlers ----------------
@app.errorhandler(413)
def payload_too_large(_error):
    if request.path.startswith("/api/"):
        return jsonify({"error": "File is too large. Maximum size is 10 MB."}), 413
    return "File is too large (max 10 MB).", 413


# ---------------- Public & Auth Routes ----------------
@app.route("/health")
def health():
    return jsonify({"status": "ok", "storage": "cloudinary" if CLOUDINARY_ENABLED else "local"})


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("chat"))
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if "user_id" in session:
        return redirect(url_for("chat"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()

        if not USERNAME_RE.match(username):
            return render_template(
                "register.html",
                error="Username must be 3–30 characters (letters, numbers, _, ., -).",
            )

        if len(password) < 6:
            return render_template(
                "register.html",
                error="Password must be at least 6 characters long.",
            )

        if User.query.filter_by(username=username).first():
            return render_template("register.html", error="Username already exists.")

        new_user = User(
            username=username,
            password_hash=generate_password_hash(password),
        )
        db.session.add(new_user)
        db.session.commit()
        return render_template("register.html", success=True)

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("chat"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = (request.form.get("password") or "").strip()

        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            return redirect(url_for("chat"))

        return render_template("login.html", error="Invalid username or password.")

    return render_template("login.html")


@app.route("/logout", methods=["POST", "GET"])
def logout():
    session.clear()
    return redirect(url_for("index"))


# ---------------- Chat Page ----------------
@app.route("/chat")
@login_required(api=False)
def chat():
    return render_template(
        "chat.html",
        username=session["username"],
        user_id=session["user_id"],
        cloudinary_enabled=CLOUDINARY_ENABLED,
    )


# ---------------- JSON API Routes ----------------
@app.route("/api/users")
@login_required(api=True)
def api_users():
    current_user_id = session["user_id"]
    query = (request.args.get("q") or "").strip()

    users_q = User.query.filter(User.id != current_user_id)
    if query:
        users_q = users_q.filter(User.username.ilike(f"%{query}%"))

    users = users_q.order_by(User.username.asc()).limit(25).all()
    return jsonify({"users": [{"id": u.id, "username": u.username} for u in users]})


@app.route("/api/chats", methods=["GET", "POST"])
@login_required(api=True)
def api_chats():
    current_user_id = session["user_id"]

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        target_username = (data.get("username") or "").strip()
        if not target_username:
            return jsonify({"error": "Target username is required."}), 400

        target_user = User.query.filter_by(username=target_username).first()
        if not target_user:
            return jsonify({"error": f"User '{target_username}' not found."}), 404
        if target_user.id == current_user_id:
            return jsonify({"error": "You cannot start a chat with yourself."}), 400

        chat_obj = get_or_create_chat(current_user_id, target_user.id)
        socketio.emit("chat_updated", {"chat_id": chat_obj.id}, room=f"user_{target_user.id}")
        return jsonify({
            "chat": {
                "id": chat_obj.id,
                "partner_id": target_user.id,
                "partner_username": target_user.username,
            }
        }), 200

    chats = Chat.query.filter(
        (Chat.user1_id == current_user_id) | (Chat.user2_id == current_user_id)
    ).all()

    chat_list = []
    for c in chats:
        partner = c.user2 if c.user1_id == current_user_id else c.user1
        last_msg = (
            Message.query.filter_by(chat_id=c.id)
            .order_by(Message.id.desc())
            .first()
        )
        preview = ""
        last_time = c.created_at.isoformat()
        if last_msg:
            last_time = last_msg.created_at.isoformat()
            if last_msg.body:
                preview = last_msg.body[:45] + ("..." if len(last_msg.body) > 45 else "")
            elif last_msg.image_url:
                preview = "📷 Encrypted Image" if last_msg.has_hidden_data else "📷 Image"

        chat_list.append({
            "id": c.id,
            "partner_id": partner.id,
            "partner_username": partner.username,
            "last_message": preview,
            "last_message_at": last_time,
        })

    chat_list.sort(key=lambda item: item["last_message_at"], reverse=True)
    return jsonify({"chats": chat_list})


@app.route("/api/messages/<int:chat_id>")
@login_required(api=True)
def api_messages(chat_id: int):
    current_user_id = session["user_id"]
    chat_obj = db.session.get(Chat, chat_id)
    if not chat_obj:
        return jsonify({"error": "Chat not found."}), 404
    if current_user_id not in (chat_obj.user1_id, chat_obj.user2_id):
        return jsonify({"error": "Forbidden."}), 403

    after_id = request.args.get("after_id", type=int) or 0
    messages = (
        Message.query.filter(Message.chat_id == chat_id, Message.id > after_id)
        .order_by(Message.id.asc())
        .all()
    )

    return jsonify({
        "messages": [serialize_message(m, current_user_id) for m in messages]
    })


@app.route("/api/send", methods=["POST"])
@login_required(api=True)
def api_send():
    current_user_id = session["user_id"]
    chat_id = request.form.get("chat_id", type=int)
    body = (request.form.get("message") or "").strip()
    hidden_message = (request.form.get("hidden_message") or "").strip()
    passphrase = (request.form.get("passphrase") or "").strip()
    image_file = request.files.get("image")

    if not chat_id:
        return jsonify({"error": "Select a conversation first."}), 400

    chat_obj = db.session.get(Chat, chat_id)
    if not chat_obj or current_user_id not in (chat_obj.user1_id, chat_obj.user2_id):
        return jsonify({"error": "Invalid or unauthorized conversation."}), 403

    has_image = bool(image_file and image_file.filename)
    if not body and not has_image:
        return jsonify({"error": "Enter a message or attach an image."}), 400

    if hidden_message and not has_image:
        return jsonify({"error": "Attach a carrier image to embed a hidden message."}), 400

    image_url = None
    has_hidden_data = False
    is_encrypted = False

    if has_image:
        if not allowed_file(image_file.filename):
            return jsonify({"error": "Unsupported image format. Use PNG, JPG, WEBP, or BMP."}), 400

        try:
            if hidden_message:
                png_buffer = encode_image(image_file.stream, hidden_message, passphrase=passphrase)
                has_hidden_data = True
                is_encrypted = bool(passphrase)
            else:
                png_buffer = convert_stream_to_png(image_file.stream)
                has_hidden_data, is_encrypted = inspect_image(png_buffer)
                png_buffer.seek(0)

            image_url = store_png_image(png_buffer)
        except SteganographyError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception as exc:
            app.logger.exception("Image processing/upload failed: %s", exc)
            return jsonify({"error": "Failed to process or store the image."}), 500

    new_msg = Message(
        chat_id=chat_obj.id,
        sender_id=current_user_id,
        body=body,
        image_url=image_url,
        has_hidden_data=has_hidden_data,
        is_encrypted=is_encrypted,
    )
    db.session.add(new_msg)
    db.session.commit()

    broadcast_payload = serialize_message(new_msg)
    socketio.emit("new_message", broadcast_payload, room=f"chat_{chat_obj.id}")
    socketio.emit("chat_updated", {"chat_id": chat_obj.id}, room=f"user_{chat_obj.user1_id}")
    socketio.emit("chat_updated", {"chat_id": chat_obj.id}, room=f"user_{chat_obj.user2_id}")

    return jsonify({"message": serialize_message(new_msg, current_user_id)}), 201


@app.route("/api/decode", methods=["POST"])
@login_required(api=True)
def api_decode():
    current_user_id = session["user_id"]
    data = request.get_json(silent=True) or {}
    message_id = data.get("message_id")
    passphrase = (data.get("passphrase") or "").strip()

    if not message_id:
        return jsonify({"error": "message_id is required."}), 400

    msg = db.session.get(Message, message_id)
    if not msg or not msg.image_url:
        return jsonify({"error": "Message image not found."}), 404

    if current_user_id not in (msg.chat.user1_id, msg.chat.user2_id):
        return jsonify({"error": "Forbidden."}), 403

    try:
        image_bytes = fetch_image_bytes(msg.image_url)
        hidden_text = decode_image(image_bytes, passphrase=passphrase)
        return jsonify({"hidden_message": hidden_text})
    except PassphraseRequiredError as exc:
        return jsonify({"error": str(exc), "code": "PASSPHRASE_REQUIRED"}), 400
    except InvalidPassphraseError as exc:
        return jsonify({"error": str(exc), "code": "INVALID_PASSPHRASE"}), 400
    except SteganographyError as exc:
        return jsonify({"error": str(exc), "code": "DECODE_ERROR"}), 422
    except Exception as exc:
        app.logger.exception("Failed to fetch/decode image: %s", exc)
        return jsonify({"error": "Could not retrieve or decode image."}), 500


@app.route("/api/decode-file", methods=["POST"])
@login_required(api=True)
def api_decode_file():
    """Standalone endpoint to decode any uploaded stego PNG image."""
    image_file = request.files.get("image")
    passphrase = (request.form.get("passphrase") or "").strip()

    if not image_file or not image_file.filename:
        return jsonify({"error": "Please upload an image file."}), 400
    if not allowed_file(image_file.filename):
        return jsonify({"error": "Unsupported file format."}), 400

    try:
        hidden_text = decode_image(image_file.stream, passphrase=passphrase)
        return jsonify({"hidden_message": hidden_text})
    except PassphraseRequiredError as exc:
        return jsonify({"error": str(exc), "code": "PASSPHRASE_REQUIRED"}), 400
    except InvalidPassphraseError as exc:
        return jsonify({"error": str(exc), "code": "INVALID_PASSPHRASE"}), 400
    except SteganographyError as exc:
        return jsonify({"error": str(exc), "code": "DECODE_ERROR"}), 422


# ---------------- WebSocket (Socket.IO) Events ----------------
@socketio.on("connect")
def handle_ws_connect():
    user_id = session.get("user_id")
    if not user_id:
        return False
    join_room(f"user_{user_id}")


@socketio.on("join_chat")
def handle_join_chat(data):
    user_id = session.get("user_id")
    if not user_id or not isinstance(data, dict):
        return

    chat_id = data.get("chat_id")
    if not chat_id:
        return

    chat_obj = db.session.get(Chat, chat_id)
    if chat_obj and user_id in (chat_obj.user1_id, chat_obj.user2_id):
        join_room(f"chat_{chat_obj.id}")


@socketio.on("leave_chat")
def handle_leave_chat(data):
    if not isinstance(data, dict):
        return
    chat_id = data.get("chat_id")
    if chat_id:
        leave_room(f"chat_{chat_id}")


@socketio.on("typing")
def handle_typing(data):
    user_id = session.get("user_id")
    username = session.get("username")
    if not user_id or not isinstance(data, dict):
        return

    chat_id = data.get("chat_id")
    is_typing = bool(data.get("is_typing"))
    chat_obj = db.session.get(Chat, chat_id)
    if chat_obj and user_id in (chat_obj.user1_id, chat_obj.user2_id):
        emit(
            "user_typing",
            {"chat_id": chat_obj.id, "username": username, "is_typing": is_typing},
            room=f"chat_{chat_obj.id}",
            include_self=False,
        )


if __name__ == "__main__":
    socketio.run(app, debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
