"""Provider-contract suites must never open real outbound sockets."""

import socket

import pytest


def test_fake_provider_suites_install_outbound_socket_blocker():
    connect = socket.socket.connect
    assert getattr(connect, "_campkit_network_blocked", False), (
        "fake-provider tests must install the outbound network blocker"
    )

    # The active guard must reject a connection attempt without calling the
    # original socket implementation (even for a documentation-only address).
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        with pytest.raises(AssertionError, match="outbound network is disabled"):
            client.connect(("198.51.100.1", 443))
