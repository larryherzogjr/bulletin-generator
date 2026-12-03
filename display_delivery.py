"""Send a Grace PowerPoint to a configured Windows share over SMB."""

from dataclasses import dataclass
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import uuid4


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


def _smb(target: DisplayTarget, directory: str, command: str, timeout: int) -> None:
    try:
        subprocess.run(
            [
                "smbclient", f"//{target.ip}/{target.share}", "-p", "445",
                "--option=client min protocol=SMB2_02", "--option=client signing=required",
                "-A", str(target.auth_file), "-c", command,
            ],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            check=True,
        )
    except FileNotFoundError as exc:
        raise DisplayDeliveryError("Install smbclient on the bulletin server to send PowerPoints.") from exc
    except subprocess.TimeoutExpired as exc:
        raise DisplayDeliveryError("The transfer timed out. Check the display PC for the file before retrying.") from exc
    except subprocess.CalledProcessError as exc:
        if b"NT_STATUS_SHARING_VIOLATION" in exc.output:
            raise DisplayDeliveryError("Close this PowerPoint on the display PC and try again.") from exc
        raise DisplayDeliveryError("Windows file sharing failed. Check the share name, credentials, and Modify permissions.") from exc
    except OSError as exc:
        raise DisplayDeliveryError("The bulletin server could not start the Windows file transfer.") from exc


def send_to_display(target: DisplayTarget, pptx: bytes, filename: str) -> None:
    if not re.fullmatch(r"grace-presentation(?:-[a-z0-9-]+)?\.pptx", filename):
        raise DisplayDeliveryError("The PowerPoint filename is invalid.")
    if not target.auth_file.is_file():
        raise DisplayDeliveryError("Set up the Windows share credentials on the bulletin server.")

    _wait_for_display(target)
    # Each request uploads to its own temporary name. Publish only after the
    # upload succeeds, so a failed copy cannot truncate the previous deck.
    remote_temp = f"bulletin-{uuid4().hex}.part"
    try:
        with TemporaryDirectory() as directory:
            (Path(directory) / "deck.pptx").write_bytes(pptx)
            try:
                _smb(target, directory, f"put deck.pptx {remote_temp}", 20)
                _smb(target, directory, f"rename {remote_temp} {filename} -f", 7)
            except DisplayDeliveryError:
                try:
                    _smb(target, directory, f"del {remote_temp}", 3)
                except DisplayDeliveryError:
                    pass
                raise
    except OSError as exc:
        raise DisplayDeliveryError("The bulletin server could not stage the PowerPoint for transfer.") from exc
