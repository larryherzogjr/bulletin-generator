import ntpath
import os
import socket
from unittest.mock import MagicMock

import pytest

import display_delivery as delivery


@pytest.fixture
def target(tmp_path):
    auth_file = tmp_path / "display.smb"
    auth_file.write_text("username = test\npassword = placeholder\ndomain = DISPLAY-PC\n")
    return delivery.DisplayTarget("192.0.2.10", "GraceSlides", auth_file)


@pytest.fixture
def share(tmp_path, monkeypatch):
    root = tmp_path / "share"
    root.mkdir()
    monkeypatch.setattr(delivery, "gettempdir", lambda: str(tmp_path))

    def local(path):
        return root.joinpath(*path.split("\\")[4:])

    def rename(src, dst, **_):
        if local(dst).exists():
            raise FileExistsError(dst)
        local(src).rename(local(dst))

    monkeypatch.setattr(delivery.smbclient, "makedirs", lambda name, **_: local(name).mkdir(exist_ok=True))
    monkeypatch.setattr(delivery.smbclient, "open_file", lambda name, mode, **_: local(name).open(mode))
    monkeypatch.setattr(delivery.smbclient, "scandir", lambda name, **_: os.scandir(local(name)))
    monkeypatch.setattr(delivery.smbclient, "listdir", lambda name, **_: os.listdir(local(name)))
    monkeypatch.setattr(delivery.smbclient, "rename", rename)
    monkeypatch.setattr(delivery.smbclient, "remove", lambda name, **_: local(name).unlink())
    monkeypatch.setattr(delivery.smbclient, "delete_session", lambda *args, **kwargs: None)
    return root


def test_send_archives_old_slides_without_overwriting_archive(target, share, monkeypatch):
    monkeypatch.setattr(delivery, "_smb_port_is_open", lambda _ip: True)
    archive = share / "OLD-SLIDES"
    archive.mkdir()
    (share / "Sunday's Slides.pptx").write_bytes(b"old")
    (share / "other; slides.PPT").write_bytes(b"other")
    (share / "notes.txt").write_text("keep")
    (share / "~$Sunday's Slides.pptx").touch()
    (archive / "SUNDAY'S SLIDES.pptx").write_bytes(b"earlier")

    delivery.send_to_display(target, b"new", "Sunday's Slides.pptx")

    assert (share / "Sunday's Slides.pptx").read_bytes() == b"new"
    assert (archive / "Sunday's Slides (2).pptx").read_bytes() == b"old"
    assert (archive / "SUNDAY'S SLIDES.pptx").read_bytes() == b"earlier"
    assert (archive / "other; slides.PPT").read_bytes() == b"other"
    assert (share / "notes.txt").is_file()
    assert (share / "~$Sunday's Slides.pptx").is_file()
    assert not list(share.glob("*.part"))


@pytest.mark.parametrize("failure", ["upload", "archive", "publish"])
def test_failed_send_restores_old_slides(target, share, monkeypatch, failure):
    monkeypatch.setattr(delivery, "_smb_port_is_open", lambda _ip: True)
    (share / "old.pptx").write_bytes(b"previous version")
    rename = delivery.smbclient.rename

    def fail_rename(src, dst, **kwargs):
        if failure == "publish" and dst.endswith("new.pptx"):
            raise OSError("publish failed")
        if failure == "archive" and ntpath.basename(src) == "old.pptx":
            raise OSError("archive failed")
        return rename(src, dst, **kwargs)

    monkeypatch.setattr(delivery.smbclient, "rename", fail_rename)
    if failure == "upload":
        def fail_upload(*args, **kwargs):
            raise OSError("upload failed")
        monkeypatch.setattr(delivery.smbclient, "open_file", fail_upload)

    with pytest.raises(delivery.DisplayDeliveryError):
        delivery.send_to_display(target, b"new", "new.pptx")

    assert not (share / "new.pptx").exists()
    assert (share / "old.pptx").read_bytes() == b"previous version"
    assert list((share / "OLD-SLIDES").iterdir()) == []
    assert not list(share.glob("*.part"))


@pytest.mark.parametrize("name", ["", "../Grace", r"sub\\Grace", "NUL.pptx", "COM2.report", "Grace?.pptx", "a" * 130])
def test_invalid_windows_filenames(name):
    with pytest.raises(ValueError, match="valid Windows filename"):
        delivery.display_filename(name)


def test_wake_on_lan_sends_magic_packet_then_waits_for_smb(target, monkeypatch):
    mac = bytes.fromhex("001122334455")
    wake_target = delivery.DisplayTarget(target.ip, target.share, target.auth_file, mac, "192.0.2.255")
    reachable = iter([False, False, True])
    monkeypatch.setattr(delivery, "_smb_port_is_open", lambda _ip: next(reachable))
    monkeypatch.setattr(delivery.time, "sleep", lambda _seconds: None)
    sender = MagicMock()
    monkeypatch.setattr(delivery.socket, "socket", sender)

    delivery._wait_for_display(wake_target)

    sender.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
    connection = sender.return_value.__enter__.return_value
    connection.setsockopt.assert_called_once_with(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    connection.sendto.assert_called_once_with(b"\xff" * 6 + mac * 16, ("192.0.2.255", 9))
