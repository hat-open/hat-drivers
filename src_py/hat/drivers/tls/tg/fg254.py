import enum
import typing

from hat import util
from hat.drivers.tls import common


class DataType(enum.Enum):
    PROPRIETARY_TIME_STAMP = 150


class ProprietaryTimeStampData(typing.NamedTuple):
    summer_time: bool
    hour: common.UInt7
    """In range [0, 23]"""
    minute: common.UInt8
    """In range [0, 59]"""
    second: common.UInt8
    """In range [0, 59]"""
    day: common.UInt8
    """In range [1, 31]"""
    month: common.UInt8
    """In range [0, 11]"""
    year: common.UInt8
    """In range [100, 199] where 115 is 2015"""


Data: typing.TypeAlias = ProprietaryTimeStampData


def encode(data: Data) -> util.Bytes:
    if isinstance(data, ProprietaryTimeStampData):
        return bytes([((0x80 if data.summer_time else 0) | data.hour),
                      data.minute,
                      data.second,
                      data.day,
                      data.month,
                      data.year])

    raise TypeError('unsupported data type')


def decode(data_type: DataType, data: util.Bytes) -> Data:
    if data_type == DataType.PROPRIETARY_TIME_STAMP:
        summer_time = bool(data[0] & 0x80)
        hour = data[0] & 0x7F
        minute = data[1]
        second = data[2]
        day = data[3]
        month = data[4]
        year = data[5]

        return ProprietaryTimeStampData(summer_time=summer_time,
                                        hour=hour,
                                        minute=minute,
                                        second=second,
                                        day=day,
                                        month=month,
                                        year=year)

    raise ValueError('unsupported data type')
