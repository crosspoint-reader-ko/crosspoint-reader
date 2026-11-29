"""Check all physical X4 Pro refreshes, including identical consecutive Home frames."""
import hashlib
from layout import require

FRAME_BYTES = 800 * 480 // 8
RECORD_BYTES = 2 + FRAME_BYTES  # driver mode, power-off flag, packed framebuffer


def frames(folder, count, start, return_pc):
    path = folder / 'panel-frames.bin'
    suffix = f'/panels.so,call={return_pc - 3:x},out='
    observers = [arg.split(suffix)[1] for arg in start['qemu'] if suffix in arg]
    require(len(observers) == 1 and observers[0].endswith('/' + path.name),
            'settled display observer is missing or refers to a different driver call')
    data = path.read_bytes()
    require(count > 0 and len(data) == count * RECORD_BYTES, 'incomplete settled framebuffer capture')
    return [hashlib.sha256(data[offset:offset + RECORD_BYTES]).hexdigest()
            for offset in range(0, len(data), RECORD_BYTES)]


def compare(base, candidate):
    require(base['before_settings'] == candidate['before_settings'],
            'settled startup refresh order changed')
    left, right = base['panel_frames'], candidate['panel_frames']
    require(len(left) == len(right), 'settled physical refresh count changed')
    for number, (original, actual) in enumerate(zip(left, right), 1):
        require(original == actual, f'settled physical refresh {number} changed')
