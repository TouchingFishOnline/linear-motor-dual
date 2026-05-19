import pyads
import config

def main():
    for port in [851]:
        print(f"\n=== Port {port} ===")
        plc = (
            pyads.Connection(config.PLC_AMS_NETID, port, config.PLC_TARGET_IP)
            if config.PLC_TARGET_IP
            else pyads.Connection(config.PLC_AMS_NETID, port)
        )
        plc.open()
        print("state:", plc.read_state())

        syms = plc.get_all_symbols()
        print("symbols:", len(syms))

        keywords = ["GVL", "Control", "Status", "g_", "test", "MAIN"]
        hits = []
        for s in syms:
            n = s.name
            if any(k in n for k in keywords):
                hits.append(n)

        print("\n--- hits (filtered) ---")
        for n in sorted(hits)[:200]:
            print(n)

        plc.close()

if __name__ == "__main__":
    main()
