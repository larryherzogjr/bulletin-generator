from pathlib import Path
import socket
from unittest.mock import MagicMock

import pytest

import display_delivery as delivery


@pytest.fixture
def target(tmp_path):
    auth_file = tmp_path / "display.smb"
    auth_file.touch()
    return delivery.DisplayTarget("192.0.2.10", "GraceSlides", auth_file)


@pytest.mark.parametrize("upload_fails", [False, True])
def test_publish_only_after_successful_upload(target, monkeypatch, upload_fails):
    monkeypatch.setattr(delivery, "_smb_port_is_open", lambda _ip: True)
    commands = []

    def smb(_target, directory, command, _timeout):
        commands.append(command.split())
        assert (Path(directory) / "deck.pptx").read_bytes() == b"pptx"
        if command.startswith("put ") and upload_fails:
            raise delivery.DisplayDeliveryError("upload failed")

    monkeypatch.setattr(delivery, "_smb", smb)
    filename = "grace-presentation-week.pptx"
    if upload_fails:
        with pytest.raises(delivery.DisplayDeliveryError, match="upload failed"):
            delivery.send_to_display(target, b"pptx", filename)
    else:
        delivery.send_to_display(target, b"pptx", filename)
    put, finish = commands
    assert put[:2] == ["put", "deck.pptx"]
    remote_temp = put[2]
    assert remote_temp.endswith(".part")
    assert finish == (["del", remote_temp] if upload_fails else ["rename", remote_temp, filename, "-f"])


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
