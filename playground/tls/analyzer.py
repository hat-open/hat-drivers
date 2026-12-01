import argparse
import sys

from hat.drivers.tls import fg3, l2
from hat.drivers.tls import l3
from hat.drivers.tls import l4
from hat.drivers.tls import fg1
from hat.drivers.tls import fg4
from hat.drivers.tls import fg254
from hat.drivers.tls import fg6
from hat.drivers.tls.tg import fg3 as fg3_tg
from hat.drivers.tls.tg import fg4_v1 as fg4_tg
from hat.drivers.tls.tg import fg7
from hat.drivers.tls.tg import fg10


FG_DEFINITIONS = {0: 'Reserved for testing purposes',
                  1: 'Traffic data acquisition',
                  2: 'Axle load data acquisition',
                  3: 'Surrounding data acquisition',
                  4: 'Variable-message sign control',
                  5: 'Reserved',
                  6: 'Operating notifications and controls TCS networks',
                  7: 'System control',
                  8: 'Speed monitoring',
                  9: 'Ramp metering',
                  **{i: 'Reserved for later generally binding definitions' for
                     i in range(10, 16)},
                  16: 'Road vehicle communication (RVC)',
                  **{i: 'Reserved for later generally binding definitions' for
                     i in range(17, 128)},
                  **{i: 'Free for manufacturer-defined function groups' for i
                     in range(128, 254)},
                  254: 'System control (internal functions)',
                  255: 'Reserved for special applications'}
DT_TYPE_DEFINITIONS = {
        3: {0: 'Reserved for special cases, not yet defined',
            1: 'DT error message',
            **{i: 'Reserved for later definitions' for i in range(2, 14)},
            14: 'Additional DT error message',
            15: 'Reserved',
            16: 'Negative acknowledgment',
            **{i: 'Reserved for later definitions' for i
               in range(17, 29)},
            29: 'Channel control',
            30: 'Time stamp',
            31: 'Reserved for latter definitions',
            32: 'Operating parameters',
            **{i: 'Reserved for later definitions' for i
               in range(33, 35)},
            35: 'Do not use for new applications any longer',
            36: 'Geographical characteristics',
            **{i: 'Reserved for later definitions' for i
               in range(37, 48)},
            48: 'Result message air temperature AT',
            49: 'Result message road surface temperatuer RT',
            50: 'Do not use for new appliaction any longer.',
            51: 'Do not use for new appliaction any longer.',
            52: 'Result message residual salt RES',
            53: 'Result message percipitation intensity PI',
            54: 'Result message air pressure AP',
            55: 'Result message relative air humidity RAH',
            56: 'Result message direction of the wind DW',
            57: 'Result message wind speed (average) WSA',
            58: 'Result message snow height SH',
            59: 'Do not use for new applications any longer.',
            60: 'Result message visibility V',
            61: 'Result message brightness B',
            62: 'Do not use for new applications any longer.',
            63: 'Do not use for new applications any longer.',
            64: 'Result message melting point temperature MPT',
            65: 'Result message freezing temperature FT',
            66: 'Result message melting point temperature DPT',
            67: 'Result message temperature in depth 1 TD1',
            68: 'Result message temperature in depth 2 TD2',
            69: 'Result message temperature in depth 3 TD3',
            70: 'Result message road surface condition RSC',
            71: 'Result message percipitation type PT',
            72: 'Result message water film thickness (WFT)',
            **{i: 'Reserved for later definitions' for i
             in range(73, 128)},
            **{i: 'Free for manufacturer-defined types' for i
             in range(128, 255)}},
        4: {0: 'Reserved for special cases, not yet defined',
            1: 'DT error message',
            2: 'Non-displayable VMS',
            3: 'Defective lamps',
            4: 'Malfunctioning text items',
            **{i: 'Reserved for later definitions' for i in range(5, 14)},
            14: 'Additional DT error message',
            15: 'Reserved for later definitions',
            16: 'Negative acknowledgment',
            17: 'Operating mode',
            **{i: 'Reserved for later definitions' for i in range(18, 20)},
            20: 'Retrieval buffer content',
            21: 'Retrieval code definition',
            **{i: 'Reserved for later definitions' for i
             in range(22, 29)},
            29: 'Channel control',
            30: 'Time stamp',
            31: 'Time stamp with sequence number',
            32: 'VMS basic setting',
            33: 'Basic setting',
            **{i: 'Reserved for later definitions' for i
             in range(34, 36)},
            36: 'Geographical characteristics',
            **{i: 'Reserved for later definitions' for i
             in range(37, 42)},
            42: 'Basic programme',
            43: 'Code list',
            44: 'Code definition',
            **{i: 'Reserved for later definitions' for i
             in range(45, 48)},
            48: 'VMS setting status',
            49: 'Brightness',
            50: 'Variable text',
            **{i: 'Reserved for later definitions' for i
             in range(51, 55)},
            55: 'Setting status',
            **{i: 'Reserved for later definitions' for i
             in range(56, 58)},
            58: 'Setting programme',
            **{i: 'Reserved for later definitions' for i
             in range(59, 128)},
            **{i: 'Reserved for later definitions' for i
             in range(128, 255)},
            192: 'Reserved for later definitions / LED controller status',
            202: 'Reserved for later definitions / Picture sequence',
            203: 'Reserved for later definitions / Luxmeter intensity',
            208: 'Reserved for later definitions / Sign configuration '
                 'version'},
        6: {0: 'Reserved for special cases, not yet defined',
            1: 'DT error message',
            **{i: 'Reserved for later definitions' for i
             in range(2, 15)},
            14: 'Additional DT error message',
            15: 'Reserved',
            16: 'Negative acknowledgment',
            **{i: 'Reserved for later definitions' for i
             in range(17, 29)},
            29: 'Channel control',
            30: 'Time stamp',
            31: 'Reserved for later definitions',
            32: 'Operating parameters',
            **{i: 'Reserved for later definitions' for i
             in range(33, 35)},
            36: 'Geographical characteristics',
            **{i: 'Reserved for later definitions' for i
             in range(37, 48)},
            48: 'Door contact',
            49: 'Temperature monitoring',
            50: 'Light',
            51: 'Power supply',
            52: 'Heating',
            53: 'Ventilation',
            54: 'Excess-voltage protection',
            55: 'Theft/vandalism protection',
            56: 'Remote monitoring of solar units',
            **{i: 'Reserved for later definitions' for i
             in range(56, 128)},
            **{i: 'Free for manufacturer-defined types' for i
             in range(128, 255)}},
        7: {1: 'DT error message (inferred)'},
        254: {0: 'Reserved for special cases, not yet defined',
              1: 'DT error message',
              **{i: 'Reserved for later definitions' for i
               in range(2, 14)},
              14: 'Additional DT error message',
              15: 'Reserved',
              16: 'Negative acknowledgment',
              17: 'Initialisation message',
              18: 'Time synchronisation',
              19: 'Communication status',
              **{i: 'Reserved for later definitions' for i
               in range(20, 28)},
              28: 'Reserved',
              29: 'Reserved for later definition',
              30: 'Time stamp',
              31: 'Reserved for later definition',
              32: 'Static device characteristics',
              33: 'DT assignment',
              **{i: 'Reserved' for i in range(34, 36)},
              36: 'Geographical characteristics',
              37: 'Reserved',
              **{i: 'Reserved for later definitions' for i
               in range(38, 128)},
              **{i: 'Free for manufacturer-defined types' for i
               in range(128, 255)}}
}
DT_SIGN_MAPPINGS = {
        3: {1: 'Air temperature',
            2: 'Relative Air Humidity',
            3: 'Dew Point Temperature',
            5: 'Wind Speed (average)',
            6: 'Wind Direction',
            7: 'Wind Speed (max)',
            8: 'Wind Direction (at max speed)',
            28: 'Brightness',
            29: 'Brightness',
            30: 'Brightness',
            33: 'Brightness',
            255: 'Broadcast'},
        4: {193: 'CPS1 Sign cluster (Island)',
            1: 'LD1-D (Island)',
            2: 'LD1-D-T (Island)',
            3: 'LD1-M (Island)',
            4: 'LD1-L (Island)',
            5: 'LD1-L-T (Island)',
            6: 'SO1 (Island)',
            194: 'CPS2 Sign cluster (Land)',
            7: 'LD2-D (Land)',
            8: 'LD2-D-T (Land)',
            9: 'LD2-M (Land)',
            10: 'LD2-L (Land)',
            11: 'LD2-L-T (Land)',
            255: 'Broadcast'},
        6: {1: 'Cabinet door (Island)',
            2: 'Cabinet door (Land)',
            255: 'Broadcast'},
        7: {1: 'BP01 - Power cmd',
            2: 'BP01 - Power status',
            3: 'BP01 - Position cmd',
            4: 'BP01 - Position confirm',
            5: 'BP01 - Err. signal',
            6: 'BP02 - Power cmd',
            7: 'BP02 - Power status',
            8: 'BP02 - Position cmd',
            9: 'BP02 - Position confirm',
            10: 'BP02 - Err. signal',
            255: 'Broadcast'}
}


def parse_dt_data(fg, dt) -> str:
    try:
        if fg == 1:
            data = fg1.decode(fg1.DataType(dt.type), dt.data)

        if fg == 3:
            try:
                data = fg3.decode(fg3.DataType(dt.type), dt.data)
            except:
                data = fg3_tg.decode(fg3_tg.DataType(dt.type), dt.data)

        if fg == 4:
            try:
                data = fg4.decode(fg4.DataType(dt.type), dt.data)
            except:
                data = fg4_tg.decode(fg4_tg.DataType(dt.type), dt.data)

        if fg == 6:
            data = fg6.decode(fg6.DataType(dt.type), dt.data)

        if fg == 7:
            data = fg7.decode(fg7.DataType(dt.type), dt.data)

        if fg == 10:
            data = fg10.decode(fg10.DataType(dt.type), dt.data)

        if fg == 254:
            data = fg254.decode(fg254.DataType(dt.type), dt.data)

        return ", ".join(f"{name}: {value}" for name, value in
                         data._asdict().items())
    except:
        return "Couldn't parse DT data"


def create_argument_parser():
    parser = argparse.ArgumentParser()
    parser.add_argument('--general-msgs', action='store_true')
    parser.add_argument('--job-number', type=int, default=None)
    parser.add_argument('--fg', type=int, default=None)
    parser.add_argument('--dt-channel', type=int, default=None)
    return parser


def main():
    parser = create_argument_parser()
    args = parser.parse_args()
    filter_active = any([args.job_number, args.fg, args.dt_channel])

    data = memoryview(bytes.fromhex(sys.stdin.read()))
    while data:
        try:
            size = l2.get_next_frame_size(data)

        except Exception:
            data = data[1:]
            continue

        if size > len(data):
            break

        frame_data, data = data[:size], data[size:]

        if not filter_active:
            write_l1(frame_data)

        try:
            frame = l2.decode_frame(frame_data)

        except Exception as e:
            write_error(e)
            continue

        if not filter_active:
            write_l2(frame)

        if isinstance(frame, l2.ShortFrame) or not frame.data:
            continue

        try:
            packet = l3.decode_packet(frame.data)

        except Exception as e:
            write_error(e)
            continue

        if not filter_active:
            write_l3(packet)

        try:
            if args.general_msgs:
                msg = l4.decode_general_msg(packet.data)

            else:
                msg, _ = l4.decode_msg(packet.data)

        except Exception as e:
            write_error(e)
            continue

        if not filter_active:
            write_l4(msg, args.job_number, args.fg, args.dt_channel)

        if filter_active:
            for inner_msg in msg.msgs:
                if any((args.job_number and
                        inner_msg.job_number == args.job_number,
                        args.fg and
                        inner_msg.function_group == args.fg,
                        args.dt_channel and
                        any([dt.channel == args.dt_channel
                             for dt in inner_msg.dts]))):
                    write_l1(frame_data)
                    write_l2(frame)
                    write_l3(packet)
                    write_l4(msg, args.job_number, args.fg, args.dt_channel)


def write_error(e):
    print(">>> ERR")
    print(f"  {e}")


def write_l1(data):
    print(">>> L1")
    print("  Data")
    print(f"    {data.hex(' ')}")


def write_l2(frame):
    print(">>> L2")

    if isinstance(frame, l2.ShortFrame):
        print("  ShortFrame")

    elif isinstance(frame, l2.ReqFrame):
        print("  ReqFrame")
        print(f"    frame_count_bit: {frame.frame_count_bit}")
        print(f"    frame_count_valid: {frame.frame_count_valid}")
        print(f"    function: {frame.function.value} ({frame.function.name})")
        print(f"    address: {frame.address}")
        print(f"    data: {frame.data.hex(' ')}")

    elif isinstance(frame, l2.ResFrame):
        print("  ResFrame")
        print(f"    access_demand: {frame.access_demand}")
        print(f"    data_flow_control: {frame.data_flow_control}")
        print(f"    function: {frame.function.value} ({frame.function.name})")
        print(f"    address: {frame.address}")
        print(f"    data: {frame.data.hex(' ')}")

    else:
        raise TypeError('unsupported frame type')


def write_l3(packet):
    print(">>> L3")
    print("  Packet")
    print(f"    priority: {packet.priority.name}")
    print(f"    pointer: {packet.pointer}")
    print(f"    addresses: {packet.addresses}")
    print(f"    data: {packet.data.hex(' ')}")


def write_l4(msg, job_number, fg, dt_channel):
    print(">>> L4")

    if isinstance(msg, l4.GeneralMsg):
        print("  GeneralMsg")
        print(f"    node: {msg.node}")

        msgs = msg.msgs

    else:
        msgs = [msg]

    for msg in msgs:
        if (job_number and msg.job_number != job_number or
                fg and msg.function_group != fg):
            continue

        if isinstance(msg, l4.ReqMsg):
            print("  ReqMsg")

        elif isinstance(msg, l4.ResMsg):
            print("  ResMsg")

        else:
            raise TypeError('unsupported msg type')

        identifier = (msg.identifier if isinstance(msg.identifier, int)
                      else msg.identifier.name)

        print(f"    function_group: {msg.function_group} "
              f"({FG_DEFINITIONS.get(msg.function_group)})")
        print(f"    identifier: {identifier}")
        print(f"    job_number: {msg.job_number}")

        for dt in msg.dts:
            if dt_channel and dt.channel != dt_channel:
                continue

            print(f"    DT ({DT_SIGN_MAPPINGS.get(msg.function_group,
                                                  {}).get(dt.channel)})")
            print(f"      channel: {dt.channel}")
            print(f"      type: {dt.type} "
                  f"({DT_TYPE_DEFINITIONS.get(
                      msg.function_group, {}).get(dt.type)})")
            print(f"      data: {dt.data.hex(' ')} "
                  f"({parse_dt_data(msg.function_group, dt)})")


if __name__ == '__main__':
    main()
