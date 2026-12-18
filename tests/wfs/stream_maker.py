"""Create ImageStreamIO streams for the tests the way edttake does; the daemon never creates one."""
import ctypes
from typing import Final

from image_stream import NAXIS, SUCCESS, UINT16, StreamError

INT16: Final = 4  # _DATATYPE_INT16, edttake's output without -U
# Room for the library's IMAGE handle (248 bytes at struct version 2.00), which is never read
HANDLE_BYTES: Final = 4096
SHARED: Final = 1
EDTTAKE_KEYWORDS: Final = 100
NO_CIRCULAR_BUFFER: Final = 0


def create_stream(library: ctypes.CDLL, name: str, shape: tuple[int, int],
                  datatype: int = UINT16) -> None:
    """Create stream name for frames of shape (height, width), replacing any of that name."""
    create = library.ImageStreamIO_createIm
    create.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long,
                       ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint8, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int]
    create.restype = ctypes.c_int
    height, width = shape
    handle = ctypes.create_string_buffer(HANDLE_BYTES)
    size = (ctypes.c_uint32 * NAXIS)(width, height)
    code = create(handle, name.encode(), NAXIS, size, datatype, SHARED, EDTTAKE_KEYWORDS,
                  NO_CIRCULAR_BUFFER)
    if code != SUCCESS:
        raise StreamError(f"could not create stream {name}: ImageStreamIO error {code}")
