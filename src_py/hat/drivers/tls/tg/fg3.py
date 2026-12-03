import enum
import struct
import typing

from hat import util
from hat.drivers.tls import common
from hat.drivers.tls.tg import fg254


class WarningState(enum.Enum):
    NO_WARNING = 0
    ICE_WARNING = 1
    ICE_ALARM = 2
    FROST_WARNING = 3
    RAIN_WARNING = 4


class DataType(enum.Enum):
    ROAD_SURFACE_WARNING = 133
    WIND_DIRECTION_PEAK = 134
    PROPRIETARY_TIME_STAMP = 150


class RoadSurfaceWarningData(typing.NamedTuple):
    warning: WarningState


class WindDirectionPeakData(typing.NamedTuple):
    value: common.UInt16


ProprietaryTimeStampData: typing.TypeAlias = fg254.ProprietaryTimeStampData


Data: typing.TypeAlias = (RoadSurfaceWarningData |
                          WindDirectionPeakData |
                          ProprietaryTimeStampData)


def encode(data: Data) -> util.Bytes:
    if isinstance(data, RoadSurfaceWarningData):
        return bytes([data.warning.value])

    if isinstance(data, WindDirectionPeakData):
        return struct.pack("<H", data.value)

    if isinstance(data, ProprietaryTimeStampData):
        return fg254.encode(data)

    raise TypeError('unsupported data type')


def decode(data_type: DataType, data: util.Bytes) -> Data:
    if data_type == DataType.ROAD_SURFACE_WARNING:
        warning = WarningState(data[0])

        return RoadSurfaceWarningData(warning=warning)

    if data_type == DataType.WIND_DIRECTION_PEAK:
        value = struct.unpack("<H", data[:2])[0]

        return WindDirectionPeakData(value=value)

    if data_type == DataType.PROPRIETARY_TIME_STAMP:
        return fg254.decode(fg254.DataType.PROPRIETARY_TIME_STAMP, data)

    raise ValueError('unsupported data type')
