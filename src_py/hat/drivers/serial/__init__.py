"""Asyncio serial communication driver"""

from hat.drivers.serial.common import (ByteSize,
                                       Parity,
                                       StopBits,
                                       EndpointInfo,
                                       Endpoint,
                                       endpoint_info_to_json)

try:
    from hat.drivers.serial import py_serial

except ImportError:
    py_serial = None

try:
    from hat.drivers.serial import native_serial

except ImportError:
    native_serial = None


__all__ = ['ByteSize',
           'Parity',
           'StopBits',
           'EndpointInfo',
           'Endpoint',
           'endpoint_info_to_json',
           'create',
           'py_serial',
           'native_serial']


async def create(port: str,
                 *,
                 name: str | None = None,
                 baudrate: int = 9600,
                 bytesize: ByteSize = ByteSize.EIGHTBITS,
                 parity: Parity = Parity.NONE,
                 stopbits: StopBits = StopBits.ONE,
                 xonxoff: bool = False,
                 rtscts: bool = False,
                 dsrdtr: bool = False,
                 silent_interval: float = 0
                 ) -> Endpoint:
    """Open serial port

    Args:
        port: port name dependent of operating system
            (e.g. `/dev/ttyUSB0`, `COM3`, ...)
        name: endpoint name
        baudrate: baud rate
        bytesize: number of data bits
        parity: parity checking
        stopbits: number of stop bits
        xonxoff: enable software flow control
        rtscts: enable hardware RTS/CTS flow control
        dsrdtr: enable hardware DSR/DTR flow control
        silent_interval: minimum time in seconds between writing two
            consecutive messages

    """
    if native_serial is not None:
        impl = native_serial

    elif py_serial is not None:
        impl = py_serial

    else:
        raise Exception('serial implementation not available')

    return await impl.create(port=port,
                             name=name,
                             baudrate=baudrate,
                             bytesize=bytesize,
                             parity=parity,
                             stopbits=stopbits,
                             xonxoff=xonxoff,
                             rtscts=rtscts,
                             dsrdtr=dsrdtr,
                             silent_interval=silent_interval)
