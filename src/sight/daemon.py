"""Common base for the SIGHT daemons: transport, broker and config sources."""

import os
import signal
import threading
from typing import Optional
from urllib.parse import quote

from libby.daemon import LibbyDaemon

# The SIGHT broker runs on hesperus, the RTC. Its credentials stay out of git:
# set them in /etc/sight/secrets.env, which every sight@ unit reads. A host
# that needs a different broker (a test bench, say) names it in
# SIGHT_BROKER_HOST.
BROKER_HOST = "sight.caltech.edu"
BROKER_HOST_ENV = "SIGHT_BROKER_HOST"
BROKER_USER_ENV = "SIGHT_RABBITMQ_USER"
BROKER_PASSWORD_ENV = "SIGHT_RABBITMQ_PASSWORD"


def broker_url() -> str:
    """Return the SIGHT broker URL, with credentials from the environment."""
    user = os.environ.get(BROKER_USER_ENV)
    password = os.environ.get(BROKER_PASSWORD_ENV)
    host = os.environ.get(BROKER_HOST_ENV) or BROKER_HOST
    if not (user and password):
        return f"amqp://{host}"
    # quote() so a password containing @ or / cannot break the URL apart
    return f"amqp://{quote(user, safe='')}:{quote(password, safe='')}@{host}"


class SightDaemon(LibbyDaemon):
    """Base for every SIGHT daemon.

    The transport is RabbitMQ, and libby's own discovery is off because the
    broker already knows who is connected.
    """

    transport = "rabbitmq"
    discovery_enabled = False

    def config_rabbitmq_url(self) -> str:
        """Return the configured URL if there is one, else the SIGHT broker."""
        return self.rabbitmq_url or broker_url()

    @classmethod
    def from_config_file(cls, path: str, daemon_id: Optional[str] = None, *,
                         env_prefix: Optional[str] = "LIBBY_") -> "SightDaemon":
        """Build a daemon, applying LIBBY_* environment overrides by default."""
        return super().from_config_file(path, daemon_id, env_prefix=env_prefix)

    def serve(self) -> None:
        """Serve until a stop request, SIGINT, SIGTERM or SIGHUP.

        libby stops cleanly on SIGINT and SIGTERM only, so a daemon run by hand would die on
        a hangup (its terminal or tmux server closing) without running on_stop.
        """
        # signal.signal() works only in the main thread, as libby's own handlers do
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGHUP, lambda _signum, _frame: self.request_stop())
        super().serve()
