"""Vectorized NumPy LSB image steganography with optional AES-256-GCM encryption."""

from io import BytesIO
import os
import struct
from typing import BinaryIO, Union

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import numpy as np
from PIL import Image

# Guard against decompression bombs on untrusted uploads (~16 megapixels max).
Image.MAX_IMAGE_PIXELS = 16_000_000

MAGIC = b"STEG"
HEADER_FORMAT = ">4sBI"  # 4-byte magic + 1-byte flags + 4-byte uint32 length
HEADER_BYTES = struct.calcsize(HEADER_FORMAT)  # 9 bytes
HEADER_BITS = HEADER_BYTES * 8  # 72 bits

FLAG_ENCRYPTED = 0x01
SALT_BYTES = 16
NONCE_BYTES = 12
KDF_ITERATIONS = 100_000

ImageSource = Union[str, os.PathLike, BinaryIO, BytesIO]


class SteganographyError(Exception):
    """Base error for steganography encoding/decoding failures."""


class PassphraseRequiredError(SteganographyError):
    """Raised when an encrypted payload is decoded without a passphrase."""


class InvalidPassphraseError(SteganographyError):
    """Raised when decryption fails due to an incorrect passphrase."""


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    """Derive a 256-bit AES key from a user passphrase and random salt."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=KDF_ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def _load_rgb_array(image_source: ImageSource) -> np.ndarray:
    """Load an image source safely as a contiguous RGB uint8 NumPy array."""
    if hasattr(image_source, "seek"):
        image_source.seek(0)

    try:
        with Image.open(image_source) as img:
            rgb_img = img.convert("RGB")
            return np.asarray(rgb_img, dtype=np.uint8)
    except Image.DecompressionBombError as exc:
        raise SteganographyError("Image dimensions exceed maximum allowed size (16 MP).") from exc
    except Exception as exc:
        raise SteganographyError("Invalid or unsupported image file.") from exc


def encode_image(
    image_source: ImageSource,
    message: str,
    passphrase: str | None = None,
) -> BytesIO:
    """Embed a UTF-8 message into an image's LSBs and return a PNG BytesIO buffer."""
    if not message:
        raise SteganographyError("Hidden message cannot be empty.")

    img_array = _load_rgb_array(image_source)
    flat = img_array.reshape(-1)

    plaintext = message.encode("utf-8")
    clean_passphrase = (passphrase or "").strip()

    if clean_passphrase:
        salt = os.urandom(SALT_BYTES)
        nonce = os.urandom(NONCE_BYTES)
        key = _derive_key(clean_passphrase, salt)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
        payload = salt + nonce + ciphertext
        flags = FLAG_ENCRYPTED
    else:
        payload = plaintext
        flags = 0

    header = struct.pack(HEADER_FORMAT, MAGIC, flags, len(payload))
    full_bytes = header + payload
    bits = np.unpackbits(np.frombuffer(full_bytes, dtype=np.uint8))

    if bits.size > flat.size:
        max_chars = max(0, (flat.size // 8) - HEADER_BYTES - (SALT_BYTES + NONCE_BYTES + 16))
        raise SteganographyError(
            f"Message is too large for this image. Try a larger image or keep text under ~{max_chars} bytes."
        )

    modified = flat.copy()
    modified[: bits.size] = (modified[: bits.size] & np.uint8(0xFE)) | bits

    encoded_img = Image.fromarray(modified.reshape(img_array.shape), mode="RGB")
    output = BytesIO()
    encoded_img.save(output, format="PNG", optimize=False)
    output.seek(0)
    return output


def inspect_image(image_source: ImageSource) -> tuple[bool, bool]:
    """Check if an image contains a StegoChat payload: returns (has_hidden_data, is_encrypted)."""
    img_array = _load_rgb_array(image_source)
    flat = img_array.reshape(-1)
    if flat.size < HEADER_BITS:
        return False, False

    header_bits = flat[:HEADER_BITS] & np.uint8(1)
    header_bytes = np.packbits(header_bits).tobytes()
    magic, flags, payload_len = struct.unpack(HEADER_FORMAT, header_bytes)

    if magic != MAGIC or payload_len == 0:
        return False, False

    total_bits = (HEADER_BYTES + payload_len) * 8
    if total_bits > flat.size:
        return False, False

    return True, bool(flags & FLAG_ENCRYPTED)


def decode_image(
    image_source: ImageSource,
    passphrase: str | None = None,
) -> str:
    """Extract and optionally decrypt a hidden message from an image's LSBs."""
    img_array = _load_rgb_array(image_source)
    flat = img_array.reshape(-1)

    if flat.size < HEADER_BITS:
        raise SteganographyError("No hidden StegoChat message found in this image.")

    header_bits = flat[:HEADER_BITS] & np.uint8(1)
    header_bytes = np.packbits(header_bits).tobytes()
    magic, flags, payload_len = struct.unpack(HEADER_FORMAT, header_bytes)

    if magic != MAGIC:
        raise SteganographyError("No hidden StegoChat message found in this image.")

    total_bits = (HEADER_BYTES + payload_len) * 8
    if payload_len == 0 or total_bits > flat.size:
        raise SteganographyError("Hidden payload appears corrupted or truncated.")

    payload_bits = flat[HEADER_BITS:total_bits] & np.uint8(1)
    payload = np.packbits(payload_bits).tobytes()

    if flags & FLAG_ENCRYPTED:
        clean_passphrase = (passphrase or "").strip()
        if not clean_passphrase:
            raise PassphraseRequiredError("This hidden message is encrypted. Enter the passphrase to decode.")

        min_len = SALT_BYTES + NONCE_BYTES + 16
        if len(payload) < min_len:
            raise SteganographyError("Encrypted payload is corrupted.")

        salt = payload[:SALT_BYTES]
        nonce = payload[SALT_BYTES : SALT_BYTES + NONCE_BYTES]
        ciphertext = payload[SALT_BYTES + NONCE_BYTES :]
        key = _derive_key(clean_passphrase, salt)

        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
        except InvalidTag as exc:
            raise InvalidPassphraseError("Incorrect passphrase. Unable to decrypt hidden message.") from exc
    else:
        plaintext = payload

    try:
        return plaintext.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SteganographyError("Hidden payload is not valid UTF-8 text.") from exc
