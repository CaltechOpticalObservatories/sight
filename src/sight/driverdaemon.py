"""Shared base class for the daemons that own a hardware device."""
import logging

from sight.daemon import SightDaemon


class SightDriverDaemon(SightDaemon):  # pylint: disable=abstract-method
    """Base class for a daemon that controls hardware through a device driver.

    The drivers are git submodules in src/sight/driver, and each builds on
    hardware_device_base, so every controller has is_connected(), get_status()
    and disconnect().
    """

    def __init__(self, controller=None) -> None:
        """Initialize the hardware driver daemon.

        libby's from_config() builds the daemon with no arguments, so a
        subclass either passes its driver here or calls this first and then
        sets self.controller. Connect the driver later, once config is loaded.
        """
        super().__init__()
        self.controller = controller

    def driver_logfile(self) -> str:
        """Return the logfile name to give a driver so it logs only into the daemon's log.

        hardware_device_base names the driver's logger after logfile and, since v1.0.2,
        gives a logger without handlers of its own a console handler and a log file in the
        working directory. A NullHandler on this child of the daemon's logger stops that,
        and its records still reach libby's handler.
        """
        name = f"{self.logger.name}.driver"
        driver_logger = logging.getLogger(name)
        if not driver_logger.handlers:
            driver_logger.addHandler(logging.NullHandler())
        return name

    def _connected(self) -> bool:
        """True when the driver holds an open session to the controller."""
        return self.controller is not None and bool(self.controller.is_connected())

    def _status(self) -> str:
        """Return the driver status as a (code, message) string."""
        if not self._connected():
            return str((-1, "ERROR: Not connected to hardware"))
        return str(self.controller.get_status())

    def _shutdown(self) -> None:
        """Disconnect from the hardware and stop the daemon."""
        self.logger.info("Shutting down")
        if self.controller is not None:
            self.controller.disconnect()
        self.request_stop()
