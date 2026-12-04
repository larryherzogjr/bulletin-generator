"""Send a Grace PowerPoint to a configured Windows share over SMB."""

from contextlib import suppress
from dataclasses import dataclass
import fcntl
from ipaddress import IPv4Address
import ntpath
import os
from pathlib import Path
import re
import socket
from tempfile import gettempdir
import time
from uuid import uuid4

import smbclient
from smbprotocol.exceptions import SMBException, SharingViolation
from smbprotocol.header import NtStatus


ARCHIVE_FOLDER = "OLD-SLIDES"
SLIDE_EXTENSIONS = {".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".ppsm"}
MAX_FILENAME_LENGTH = 125


class DisplayDeliveryError(RuntimeError):
    """The display PC could not receive the presentation."""


@dataclass(frozen=True)
class DisplayTarget:
    ip: str
    share: str
    auth_file: Path
    mac: bytes | None = None
    broadcast: str | None = None


def display_is_enabled() -> bool:
    return bool(os.environ.get("BULLETIN_DISPLAY_IP"))


def load_display_target() -> DisplayTarget:
    try:
        ip = str(IPv4Address(os.environ["BULLETIN_DISPLAY_IP"]))
        share = os.environ.get("BULLETIN_DISPLAY_SHARE", "GraceSlides")
        auth_file = Path(os.environ["BULLETIN_DISPLAY_AUTH_FILE"])
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", share) or not auth_file.is_absolute():
            raise ValueError

        mac = os.environ.get("BULLETIN_DISPLAY_MAC", "").replace(":", "").replace("-", "")
        broadcast = os.environ.get("BULLETIN_DISPLAY_BROADCAST", "")
        if mac or broadcast:
            if not re.fullmatch(r"[0-9a-fA-F]{12}", mac):
                raise ValueError
            return DisplayTarget(ip, share, auth_file, bytes.fromhex(mac), str(IPv4Address(broadcast)))
        return DisplayTarget(ip, share, auth_file)
    except (KeyError, ValueError) as exc:
        raise DisplayDeliveryError("Check the display PC settings on the bulletin server.") from exc


def _smb_port_is_open(ip: str) -> bool:
    try:
        with socket.create_connection((ip, 445), timeout=1):
            return True
    except OSError:
        return False


def _wait_for_display(target: DisplayTarget) -> None:
    if _smb_port_is_open(target.ip):
        return
    if target.mac is None or target.broadcast is None:
        raise DisplayDeliveryError("The display PC share is unreachable. Check that the PC is awake and connected.")

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sender.sendto(b"\xff" * 6 + target.mac * 16, (target.broadcast, 9))
    except OSError as exc:
        raise DisplayDeliveryError("The bulletin server could not send the wake-on-LAN packet.") from exc

    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if _smb_port_is_open(target.ip):
            return
        time.sleep(1)
    raise DisplayDeliveryError("The display PC share did not respond after wake-on-LAN. Check the PC and try again.")

def display_filename(value: str) -> str:
    """Validate a single Windows filename and add the PowerPoint extension."""
    value = value.strip()
    stem = value[:-5] if value.lower().endswith(".pptx") else value
    reserved = re.fullmatch(
        r"CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$",
        stem.split(".", 1)[0].rstrip(), re.IGNORECASE,
    )
    if (
        not stem or stem in {".", ".."} or stem.endswith((".", " "))
        or re.search(r'[<>:"/\\|?*\x00-\x1f]', stem)
        or reserved or stem.startswith("~$")
        or len(stem.encode("utf-16-le")) // 2 + 5 > MAX_FILENAME_LENGTH
    ):
        raise ValueError(
            f"Enter a valid Windows filename up to {MAX_FILENAME_LENGTH} characters, including .pptx."
        )
    return f"{stem}.pptx"


def _credentials(path: Path) -> tuple[str, str]:
    entries = {}
    try:
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep:
                entries[key.strip().lower()] = value.strip()
        username = entries["username"]
        password = entries["password"]
        if not username or not password:
            raise ValueError
    except (KeyError, OSError, ValueError) as exc:
        raise DisplayDeliveryError("Set up the Windows share credentials on the bulletin server.") from exc
    domain = entries.get("domain")
    if domain and "\\" not in username and "@" not in username:
        username = f"{domain}\\{username}"
    return username, password


def _archive_name(filename: str, used: set[str]) -> str:
    if filename.casefold() not in used:
        return filename
    stem, extension = ntpath.splitext(filename)
    index = 2
    while True:
        candidate = f"{stem[:100]} ({index}){extension}"
        if candidate.casefold() not in used:
            return candidate
        index += 1


def _publish(share: str, pptx: bytes, filename: str, session: dict) -> None:
    archive = ntpath.join(share, ARCHIVE_FOLDER)
    smbclient.makedirs(archive, exist_ok=True, **session)
    staged = ntpath.join(share, f"bulletin-{uuid4().hex}.part")
    moved = []
    try:
        # Upload first. Leave existing files in place if the upload fails.
        with smbclient.open_file(staged, "xb", **session) as deck:
            deck.write(pptx)
        with smbclient.scandir(share, **session) as entries:
            old_names = [
                entry.name for entry in entries
                if not entry.name.startswith("~$")
                and ntpath.splitext(entry.name)[1].lower() in SLIDE_EXTENSIONS
                and entry.is_file(follow_symlinks=False)
            ]
        used = {name.casefold() for name in smbclient.listdir(archive, **session)}
        for old_name in old_names:
            old_path = ntpath.join(share, old_name)
            archived_name = _archive_name(old_name, used)
            archived_path = ntpath.join(archive, archived_name)
            smbclient.rename(old_path, archived_path, **session)
            used.add(archived_name.casefold())
            moved.append((old_path, archived_path))
        smbclient.rename(staged, ntpath.join(share, filename), **session)
    except (OSError, SMBException) as exc:
        rollback_failed = False
        for old_path, archived_path in reversed(moved):
            try:
                smbclient.rename(archived_path, old_path, **session)
            except (OSError, SMBException):
                rollback_failed = True
        with suppress(OSError, SMBException):
            smbclient.remove(staged, **session)
        if rollback_failed:
            raise DisplayDeliveryError(
                "The send stopped partway through. Check GraceSlides and OLD-SLIDES before retrying."
            ) from exc
        raise


def send_to_display(target: DisplayTarget, pptx: bytes, filename: str) -> None:
    filename = display_filename(filename)
    username, password = _credentials(target.auth_file)
    _wait_for_display(target)
    session = {
        "connection_cache": {},
        "connection_timeout": 8,
        "username": username,
        "password": password,
        "auth_protocol": "ntlm",
        "require_signing": True,
    }
    share = rf"\\{target.ip}\{target.share}"
    try:
        # Serialize sends across the Gunicorn workers on this VM.
        fd = os.open(
            Path(gettempdir()) / "bulletin-display.lock",
            os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600,
        )
        with os.fdopen(fd, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise DisplayDeliveryError("Another PowerPoint is being sent. Wait a moment and try again.") from exc
            _publish(share, pptx, filename, session)
    except SharingViolation as exc:
        raise DisplayDeliveryError("Close the old PowerPoint on the display PC and try again.") from exc
    except (OSError, SMBException) as exc:
        if getattr(exc, "ntstatus", None) == NtStatus.STATUS_SHARING_VIOLATION:
            raise DisplayDeliveryError("Close the old PowerPoint on the display PC and try again.") from exc
        raise DisplayDeliveryError(
            "Windows file sharing failed. Check the share, credentials, and Modify permissions."
        ) from exc
    finally:
        with suppress(OSError, SMBException):
            smbclient.delete_session(target.ip, connection_cache=session["connection_cache"], timeout=3)
