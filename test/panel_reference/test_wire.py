"""Run fault-injection guests on the X3 GPSPI model with the actual wire plugin."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from reference import compare, wire


def run_guest(args, directory, mode):
    elf = directory / f"{mode}.elf"
    trace = directory / f"{mode}.txt"
    subprocess.run([args.cc, "-march=rv32im_zicsr", "-mabi=ilp32", "-nostdlib", "-Wl,-Ttext=0x40000000",
                    "-D" + mode, Path(__file__).with_name("wire_guest.S"), "-o", elf], check=True)
    proc = subprocess.run([args.qemu, "-machine", "x3", "-icount", "shift=0,sleep=off",
                           "-display", "none", "-serial", "none", "-monitor", "none", "-nic", "none",
                           "-semihosting", "-kernel", elf, "-plugin", f"{args.plugin},out={trace}",
                           "-d", "guest_errors"], capture_output=True, text=True, timeout=15)
    if proc.returncode:
        raise RuntimeError(f"{mode}: QEMU exited {proc.returncode}: {proc.stderr}")
    if mode == "BUSY" and "USR while transfer pending" not in proc.stderr:
        raise AssertionError("emulator did not drop the busy launch")
    return trace


def main(args, directory):
    good = run_guest(args, directory, "CONTROL")
    # Command 0x13, five data bytes in FIFO byte order, then refresh 0x12.
    digest = sha256(bytes.fromhex("0013 0101 0102 0103 0104 0105 0012")).hexdigest()
    assert wire(good)[0] == ["RESET", f"1312 7 {digest}"]
    print("CONTROL: exact command/data digest, seven bytes, one refresh")

    irq = run_guest(args, directory, "IRQ_REFILL")
    payload = bytes.fromhex("0013") + bytes.fromhex("0111") * 64 + bytes.fromhex("0177") * 35
    frames, _, refreshes = wire(irq)
    assert frames == ["RESET", f"13 100 {sha256(payload).hexdigest()}", f"12 1 {sha256(bytes.fromhex('0012')).hexdigest()}"]
    assert refreshes == 1
    print("IRQ_REFILL: two real interrupts, 64 + 35 FIFO bytes and final CS release without a CMD poll")

    for mode, reason in [("OVERLAP", "FIFO refill before completion"), ("BUSY", "launch before completion"), ("EARLY_CS", "GPIO changed before completion"),
                         ("EARLY_DISABLE", "GPIO changed before completion"), ("STALE", "stale FIFO word")]:
        bad = run_guest(args, directory, mode)
        assert f"INVALID {reason}" in bad.read_text().splitlines()
        try:
            wire(bad)
        except ValueError:
            print(f"{mode}: rejected ({reason})")
        else:
            raise AssertionError(f"{mode} was accepted")

    for mode, size in [("DROPPED", 2), ("SHORT", 6)]:
        bad = run_guest(args, directory, mode)
        frames, _, refreshes = wire(bad)
        assert frames[1].startswith(f"1312 {size} ") and refreshes == 1
        try:
            compare(good, bad)
        except ValueError as exc:
            if "first difference" not in str(exc):
                raise
            print(f"{mode}: {size} bytes and a refresh, failed comparison")
        else:
            raise AssertionError(f"{mode} matched the control")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="riscv32-esp-elf-gcc")
    parser.add_argument("--qemu", required=True, help="path to qemu-system-riscv32")
    parser.add_argument("--plugin", type=Path, required=True)
    with TemporaryDirectory() as scratch:
        main(parser.parse_args(), Path(scratch))
