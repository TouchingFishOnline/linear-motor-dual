import pyads
from config import PLC_AMS_NETID, PLC_TARGET_IP

def try_port(port: int):
    print(f"\n=== Port {port} ===")
    plc = pyads.Connection(PLC_AMS_NETID, port, PLC_TARGET_IP) if PLC_TARGET_IP else pyads.Connection(PLC_AMS_NETID, port)
    try:
        plc.open()
        print("state:", plc.read_state())
        try:
            syms = plc.get_all_symbols()
            print("symbols:", len(syms))
            for s in syms[:10]:
                print(" ", s.name)
        except Exception as e:
            print("get_all_symbols failed:", repr(e))
    except Exception as e:
        print("open failed:", repr(e))
    finally:
        try:
            plc.close()
        except Exception:
            pass

if __name__ == "__main__":
    for p in [851, 852, 853, 854]:
        try_port(p)
