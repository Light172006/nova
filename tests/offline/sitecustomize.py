"""Block external sockets in pytest and its Python subprocesses."""

import ipaddress
import socket
import sys


def install() -> None:
    if getattr(sys, "_nova_offline_tests", False):
        return

    def offline(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.sendmsg"}:
            if args[0].family not in {socket.AF_INET, socket.AF_INET6}:
                return
            host = args[1][0] if args[1] else None
        elif event in {
            "socket.getaddrinfo",
            "socket.gethostbyname",
            "socket.gethostbyaddr",
            "socket.getnameinfo",
        }:
            host = args[0][0] if event == "socket.getnameinfo" else args[0]
        else:
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        raise PermissionError("External network is disabled in NOVA tests.")

    sys.addaudithook(offline)
    sys._nova_offline_tests = True


install()
